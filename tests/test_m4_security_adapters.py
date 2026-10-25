"""Deterministic adapter faults. These do not substitute for real integrations."""
from contextlib import contextmanager
from hashlib import sha256
from io import BytesIO
import json
import socket
import struct
from threading import Thread
from uuid import uuid4

import pytest

from app.scanning.base import ScanOutcome
from app.scanning.clamav import ClamAVScanner
from app.storage.configuration import StorageConfigurationError, StorageSettings, load_storage_settings
from app.storage.local import DocumentIntegrityError, DocumentTooLargeError
from app.storage.s3 import S3DocumentStorage, StorageUnavailableError


@contextmanager
def protocol_peer(result=b"stream: OK\x00", version=b"ClamAV 1.4.3/28000/Sun Oct 25 00:00:00 2026\x00", after=None):
    """A protocol simulator, explicitly NOT a real ClamAV engine."""
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    listener.listen(3)
    listener.settimeout(3)
    received, errors = [], []
    def exact(connection, count):
        data = b""
        while len(data) < count:
            part = connection.recv(count-len(data))
            if not part:
                raise EOFError
            data += part
        return data
    def serve():
        try:
            for stage in range(3):
                with listener.accept()[0] as connection:
                    connection.settimeout(3)
                    command = b""
                    while not command.endswith(b"\x00"):
                        command += exact(connection, 1)
                    if command == b"zVERSION\x00":
                        connection.sendall((after if stage == 2 and after is not None else version))
                    else:
                        assert command == b"zINSTREAM\x00"
                        chunks = []
                        while count := struct.unpack("!I", exact(connection, 4))[0]:
                            assert count <= 64 * 1024
                            chunks.append(exact(connection, count))
                        received.append(b"".join(chunks))
                        connection.sendall(result)
        except (OSError, EOFError):
            pass  # Expected early close for bounded protocol rejection.
        except Exception as error:
            errors.append(type(error).__name__)
    thread = Thread(target=serve, daemon=True)
    thread.start()
    try:
        yield listener.getsockname()[1], received
    finally:
        listener.close()
        thread.join(4)
        assert not thread.is_alive()
        assert not errors


@pytest.mark.parametrize("response,outcome,code", [
    (b"stream: OK\x00", ScanOutcome.CLEAN, "POLICY_ACCEPTED"),
    (b"stream: Synthetic.Test.Signature FOUND\x00", ScanOutcome.PROHIBITED, "PROHIBITED_CONTENT"),
    (b"stream: Heuristics.Limits.Exceeded.MaxFileSize FOUND\x00", ScanOutcome.INCONCLUSIVE, "SCANNER_RESOURCE_LIMIT"),
    (b"unknown result\x00", ScanOutcome.TECHNICAL_ERROR, "SCANNER_PROTOCOL_ERROR"),
    (b"stream: bounded synthetic error ERROR\x00",ScanOutcome.TECHNICAL_ERROR,"SCANNER_ENGINE_FAILURE"),
])
def test_clamd_stream_protocol_and_bounded_results(response, outcome, code):
    content = b"synthetic harmless scan bytes" * 4000
    with protocol_peer(response) as (port, received):
        result = ClamAVScanner(port=port).scan(BytesIO(content))
        assert (result.outcome, result.code) == (outcome, code)
        assert received == [content]
        assert result.engine_version == "1.4.3" and result.definition_version == "28000"
        assert "Synthetic.Test.Signature" not in repr(result)


def test_definition_change_cannot_report_policy_acceptance():
    with protocol_peer(after=b"ClamAV 1.4.3/28001/Sun Oct 25 01:00:00 2026\x00") as (port, _):
        result = ClamAVScanner(port=port).scan(BytesIO(b"harmless"))
    assert result.outcome == ScanOutcome.TECHNICAL_ERROR
    assert result.code == "SCANNER_DEFINITIONS_CHANGED"


@pytest.mark.parametrize("response", [b"X"*514, b"stream: OK\x00extra\x00", b"\xff\x00"])
def test_untrusted_protocol_response_never_releases(response):
    with protocol_peer(response) as (port, _):
        result = ClamAVScanner(port=port).scan(BytesIO(b"harmless"))
    assert result.outcome != ScanOutcome.CLEAN
    assert len(result.code) <= 40


def test_unavailable_scanner_is_technical_not_malicious():
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
    result = ClamAVScanner(port=port).scan(BytesIO(b"harmless"))
    assert result.outcome == ScanOutcome.TECHNICAL_ERROR
    assert result.code == "SCANNER_UNAVAILABLE"


@pytest.mark.parametrize("patch", [{"host":"remote.invalid"},{"port":0},{"max_bytes":21*1024*1024},
                                    {"timeout_seconds":float('nan')},{"timeout_seconds":61}])
def test_scanner_configuration_is_bounded_and_local(patch):
    with pytest.raises(ValueError, match="^SCANNER_CONFIGURATION_INVALID$"):
        ClamAVScanner(**patch)


def test_scanner_timeout_is_bounded(monkeypatch):
    def unavailable(*args, **kwargs):
        raise TimeoutError("private transport detail")
    monkeypatch.setattr(socket, 'create_connection', unavailable)
    result = ClamAVScanner().scan(BytesIO(b"harmless"))
    assert (result.outcome,result.code) == (ScanOutcome.TECHNICAL_ERROR,"SCANNER_TIMEOUT")
    assert 'private' not in repr(result)


@pytest.mark.parametrize("environment", ["production", "staging"])
def test_production_local_storage_fails_closed(environment):
    with pytest.raises(StorageConfigurationError, match="^STORAGE_CONFIGURATION_INVALID$"):
        StorageSettings(_env_file=None).validate_environment(environment)


@pytest.mark.parametrize("endpoint", ["http://objects.invalid", "https://user:synthetic-marker@objects.invalid",
                                      "https://objects.invalid/path", "https://objects.invalid?key=synthetic-marker"])
def test_storage_endpoint_failure_is_redacted(endpoint):
    settings = StorageSettings(_env_file=None,backend='s3',bucket='private-test',endpoint=endpoint)
    with pytest.raises(StorageConfigurationError) as caught:
        settings.validate_environment('production')
    assert str(caught.value) == 'STORAGE_CONFIGURATION_INVALID'
    assert 'synthetic-marker' not in str(caught.value)


def test_insecure_loopback_is_only_an_explicit_test_exception():
    settings = StorageSettings(_env_file=None,backend='s3',bucket='private-test',endpoint='http://127.0.0.1:9000',allow_insecure_local_test=True)
    settings.validate_environment('testing')
    with pytest.raises(StorageConfigurationError):settings.validate_environment('production')


def test_malformed_secret_configuration_does_not_echo_input(monkeypatch):
    monkeypatch.setenv('DOCUMENT_STORE_CONNECT_TIMEOUT_SECONDS','synthetic-secret-marker')
    with pytest.raises(StorageConfigurationError) as caught:
        load_storage_settings('production')
    assert str(caught.value) == 'STORAGE_CONFIGURATION_INVALID'


class ProviderError(Exception):
    def __init__(self, code):
        super().__init__('synthetic credential-bearing provider detail')
        self.response={'Error':{'Code':code}}


class ObjectPeer:
    """Deterministic provider fake; no real object-store acceptance claim."""
    def __init__(self):
        self.objects={}
        self.calls=[]
    def put_object(self, **kwargs):
        self.calls.append(('put',kwargs))
        key=kwargs['Key']
        assert kwargs['IfNoneMatch']=='*'
        assert kwargs['ServerSideEncryption']=='AES256'
        if key in self.objects:raise ProviderError('PreconditionFailed')
        self.objects[key]=kwargs['Body'].read()
        return {}
    def get_object(self, **kwargs):
        self.calls.append(('get',kwargs))
        if kwargs['Key'] not in self.objects:raise ProviderError('NoSuchKey')
        data=self.objects[kwargs['Key']]
        return {'Body':BytesIO(data),'ContentLength':len(data),'ServerSideEncryption':'AES256'}
    def head_object(self, **kwargs):
        if kwargs['Key'] not in self.objects:raise ProviderError('NoSuchKey')
        return {'ContentLength':len(self.objects[kwargs['Key']]),'ServerSideEncryption':'AES256'}
    def delete_object(self, **kwargs):
        self.objects.pop(kwargs['Key'],None)


def test_object_adapter_exclusive_stream_head_inspect_and_cleanup():
    peer=ObjectPeer()
    storage=S3DocumentStorage(client=peer,bucket='private-test',max_size_bytes=1024*1024)
    tenant,identity=uuid4(),uuid4()
    data=b'synthetic document bytes'
    stored=storage.store(organization_id=tenant,document_id=identity,source=BytesIO(data))
    assert stored.content_sha256==sha256(data).hexdigest()
    assert storage.head(stored.storage_reference)['ContentLength']==len(data)
    assert storage.inspect(stored.storage_reference)==stored
    assert storage.read_verified(stored.storage_reference,expected_size_bytes=len(data),expected_sha256=stored.content_sha256)==data
    with pytest.raises(FileExistsError):storage.store(organization_id=tenant,document_id=identity,source=BytesIO(b'other'))
    assert peer.objects[stored.storage_reference]==data
    storage.delete(stored.storage_reference)
    storage.delete(stored.storage_reference)
    with pytest.raises(FileNotFoundError):storage.head(stored.storage_reference)


@pytest.mark.parametrize('reference',['../document','bucket/key','https://objects.invalid/key',str(uuid4()),'a/b/c'])
def test_object_reference_is_never_caller_path_authority(reference):
    peer=ObjectPeer();storage=S3DocumentStorage(client=peer,bucket='private-test',max_size_bytes=100)
    with pytest.raises(ValueError,match='STORAGE_REFERENCE_INVALID'):storage.open_document(reference)
    assert not peer.calls


def test_object_size_and_integrity_failure_are_bounded():
    peer=ObjectPeer();storage=S3DocumentStorage(client=peer,bucket='private-test',max_size_bytes=10)
    with pytest.raises(DocumentTooLargeError):storage.store(organization_id=uuid4(),document_id=uuid4(),source=BytesIO(b'x'*11))
    assert not peer.calls
    stored=storage.store(organization_id=uuid4(),document_id=uuid4(),source=BytesIO(b'123'))
    with pytest.raises(DocumentIntegrityError):storage.read_verified(stored.storage_reference,expected_size_bytes=3,expected_sha256='0'*64)


def test_object_provider_errors_never_expose_details():
    class Broken(ObjectPeer):
        def head_object(self, **kwargs):raise ProviderError('AccessDenied')
    storage=S3DocumentStorage(client=Broken(),bucket='private-test',max_size_bytes=100)
    with pytest.raises(StorageUnavailableError) as caught:storage.head(f'{uuid4()}/{uuid4()}')
    assert str(caught.value)=='STORAGE_UNAVAILABLE'
    assert caught.value.__suppress_context__


@pytest.mark.parametrize('mode',['private','public_acl','public_policy','unknown','unavailable','malformed_acl'])
def test_private_bucket_verification_never_accepts_public_or_unknown(mode):
    class Peer(ObjectPeer):
        def get_bucket_acl(self,**kwargs):
            if mode=='unavailable':raise ProviderError('AccessDenied')
            if mode=='malformed_acl':return {}
            return {'Grants':[{'Grantee':{'URI':'http://acs.amazonaws.com/groups/global/AllUsers'}}] if mode=='public_acl' else []}
        def get_bucket_policy_status(self,**kwargs):
            return {} if mode=='unknown' else {'PolicyStatus':{'IsPublic':mode=='public_policy'}}
    storage=S3DocumentStorage(client=Peer(),bucket='private-test',max_size_bytes=100)
    if mode=='private':storage.verify_private_bucket()
    else:
        with pytest.raises(StorageUnavailableError):storage.verify_private_bucket()


def test_sdk_factory_enforces_tls_private_bucket_timeouts_and_no_fallback(monkeypatch,tmp_path):
    import boto3
    from app.storage.configuration import create_object_storage
    calls=[]
    class Peer(ObjectPeer):
        def get_bucket_acl(self,**kwargs):return {'Grants':[]}
        def get_bucket_policy_status(self,**kwargs):return {'PolicyStatus':{'IsPublic':False}}
    def factory(kind,**kwargs):calls.append((kind,kwargs));return Peer()
    monkeypatch.setattr(boto3,'client',factory)
    settings=StorageSettings(_env_file=None,backend='s3',bucket='private-test',endpoint='https://objects.example.test')
    storage=create_object_storage(settings,1024)
    assert isinstance(storage,S3DocumentStorage)
    kind,kwargs=calls[0]
    assert kind=='s3' and kwargs['verify'] is True
    assert kwargs['use_ssl'] is True
    assert kwargs['config'].ignore_configured_endpoint_urls is True
    assert kwargs['config'].signature_version=='s3v4'
    assert kwargs['config'].max_pool_connections==2
    assert kwargs['config'].connect_timeout==3 and kwargs['config'].read_timeout==10
    assert kwargs['config'].retries['total_max_attempts']==2
    def failure(*args,**kwargs):raise RuntimeError('synthetic credential marker')
    monkeypatch.setattr(boto3,'client',failure)
    with pytest.raises(StorageConfigurationError) as caught:create_object_storage(settings,1024)
    assert str(caught.value)=='STORAGE_CONFIGURATION_INVALID'


@pytest.mark.parametrize('setting,value',[
    ('WORKER_DATABASE_URL','postgresql://scan:synthetic-credential-marker@bad host/database'),
    ('DOCUMENT_SCANNER_TIMEOUT_SECONDS','synthetic-credential-marker'),
    ('WORKER_DATABASE_URL',''),
])
def test_scan_process_startup_is_bounded_and_credential_safe(setting,value):
    import os,subprocess,sys
    environment={k:v for k,v in os.environ.items() if not k.startswith(('WORKER_','DOCUMENT_SCANNER_','DOCUMENT_STORE_'))}
    environment.update(APP_ENVIRONMENT='testing',DATABASE_URL='sqlite+pysqlite://',
        WORKER_DATABASE_URL='postgresql+psycopg://scan:synthetic-credential-marker@127.0.0.1:1/ap_employee_test',
        WORKER_SERVICE_IDENTITY_ID=str(uuid4()),WORKER_ORGANIZATION_ID=str(uuid4()))
    environment[setting]=value
    # Connection attempts are a test failure, even if a startup bug catches one.
    script="import socket,runpy; socket.create_connection=lambda *a,**k: (_ for _ in ()).throw(AssertionError('CONNECTION_ATTEMPTED')); runpy.run_module('app.scan_worker',run_name='__main__')"
    result=subprocess.run([sys.executable,'-c',script],env=environment,capture_output=True,text=True,timeout=15)
    output=result.stdout+result.stderr
    assert result.returncode!=0
    assert 'SCAN_CONFIGURATION_INVALID' in output
    assert not any(value in output for value in ('synthetic-credential-marker','Traceback','postgresql://','postgresql+','CONNECTION_ATTEMPTED'))
