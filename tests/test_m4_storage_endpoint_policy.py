"""F1: real boto3 endpoint resolution under isolated synthetic SDK config.

No AWS credentials or developer shared configuration are used. Production cases
abort HTTPS requests at before-send, but let HTTP reach a harmless local peer so
the original defect would produce an observable, failing plaintext request.
"""
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from threading import Thread
from urllib.parse import urlsplit
import os

import boto3
from botocore.config import Config
from botocore.stub import Stubber
import pytest

from app.storage.configuration import StorageConfigurationError,StorageSettings,create_object_storage
from app.storage.s3 import S3DocumentStorage


@pytest.fixture
def sdk(monkeypatch,tmp_path):
    for key in tuple(os.environ):
        if key.startswith('AWS_'):monkeypatch.delenv(key)
    config=tmp_path/'aws-config'
    config.write_text('[default]\nregion = us-east-1\n',encoding='utf-8')
    credentials=tmp_path/'aws-credentials'
    credentials.write_text('',encoding='utf-8')
    monkeypatch.setenv('AWS_CONFIG_FILE',str(config))
    monkeypatch.setenv('AWS_SHARED_CREDENTIALS_FILE',str(credentials))
    monkeypatch.setenv('AWS_EC2_METADATA_DISABLED','true')
    # Scoped test reset, not a production SDK mutation: every test resolves the
    # actual SDK environment/profile chain afresh, without cached user config.
    monkeypatch.setattr(boto3,'DEFAULT_SESSION',None)
    try:
        yield config
    finally:
        config.unlink(missing_ok=True)
        credentials.unlink(missing_ok=True)


@contextmanager
def http_peer():
    received=[]
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*args):pass
        def do_GET(self):
            received.append(self.command)
            if '?acl' in self.path:
                data=b'<AccessControlPolicy><Owner><ID>synthetic-owner</ID></Owner><AccessControlList/></AccessControlPolicy>'
            elif '?policyStatus' in self.path:
                data=b'<PolicyStatus><IsPublic>false</IsPublic></PolicyStatus>'
            else:
                self.send_error(400);return
            self.send_response(200)
            self.send_header('Content-Type','application/xml')
            self.send_header('Content-Length',str(len(data)))
            self.end_headers();self.wfile.write(data)
    server=ThreadingHTTPServer(('127.0.0.1',0),Handler)
    server.daemon_threads=True
    thread=Thread(target=server.serve_forever,kwargs={'poll_interval':0.01},daemon=True)
    thread.start()
    try:yield f'http://127.0.0.1:{server.server_port}',received
    finally:
        server.shutdown();server.server_close();thread.join(3)
        assert not thread.is_alive()


def storage_settings(endpoint=None,**kwargs):
    return StorageSettings(_env_file=None,backend='s3',bucket='private-test',endpoint=endpoint,
        access_key_id='synthetic-test-only',secret_access_key='synthetic-test-only',**kwargs)


def configure_override(source,endpoint,config,monkeypatch):
    if source in ('service_environment','all_sources','false_sdk_ignore'):
        monkeypatch.setenv('AWS_ENDPOINT_URL_S3',endpoint)
    if source in ('global_environment','all_sources'):
        monkeypatch.setenv('AWS_ENDPOINT_URL',endpoint)
    if source in ('shared_service','all_sources'):
        config.write_text('[default]\nregion = us-east-1\nservices = isolated\n'
            'ignore_configured_endpoint_urls = false\n'
            '[services isolated]\ns3 =\n  endpoint_url = '+endpoint+'\n',encoding='utf-8')
    if source=='shared_profile':
        config.write_text('[default]\nregion = us-east-1\nendpoint_url = '+endpoint+'\n',encoding='utf-8')
    if source=='false_sdk_ignore':monkeypatch.setenv('AWS_IGNORE_CONFIGURED_ENDPOINT_URLS','false')


@pytest.mark.parametrize('source',['service_environment','global_environment','shared_service','shared_profile'])
def test_actual_sdk_without_application_policy_resolves_external_overrides(sdk,monkeypatch,source):
    with http_peer() as (endpoint,received):
        configure_override(source,endpoint,sdk,monkeypatch)
        client=boto3.client('s3',region_name='us-east-1',aws_access_key_id='synthetic-test-only',
            aws_secret_access_key='synthetic-test-only',config=Config(signature_version='s3v4'))
        try:assert client.meta.endpoint_url==endpoint
        finally:client.close()
        assert received==[]  # Client construction itself does not send an API request.


@pytest.mark.parametrize('source',['service_environment','global_environment','shared_service','shared_profile','all_sources','false_sdk_ignore'])
def test_production_ignores_http_sdk_overrides_before_any_plaintext_request(sdk,monkeypatch,source):
    with http_peer() as (endpoint,received):
        configure_override(source,endpoint,sdk,monkeypatch)
        session=boto3.Session()
        monkeypatch.setattr(boto3,'DEFAULT_SESSION',session)
        prepared=[]
        def guard(request,**kwargs):
            prepared.append(urlsplit(request.url))
            if prepared[-1].scheme=='https':
                raise RuntimeError('TEST_HTTPS_NETWORK_BOUNDARY')
            # Deliberately let HTTP reach the isolated peer: a regression in the
            # flag would be observed, not hidden by a universal network mock.
        session.events.register('before-send.s3',guard)
        settings=storage_settings();settings.validate_environment('production')
        with pytest.raises(StorageConfigurationError,match='^STORAGE_CONFIGURATION_INVALID$'):
            create_object_storage(settings,1024)
        assert len(prepared)==1
        assert prepared[0].scheme=='https'
        assert prepared[0].hostname in ('s3.amazonaws.com','s3.us-east-1.amazonaws.com')
        assert received==[], 'Production sent plaintext S3 API traffic to the SDK override'


def stub_privacy(monkeypatch):
    original=S3DocumentStorage.verify_private_bucket
    def verify(storage):
        with Stubber(storage.client) as stub:
            stub.add_response('get_bucket_acl',{'Grants':[]},{'Bucket':'private-test'})
            stub.add_response('get_bucket_policy_status',{'PolicyStatus':{'IsPublic':False}},{'Bucket':'private-test'})
            original(storage)
            stub.assert_no_pending_responses()
    monkeypatch.setattr(S3DocumentStorage,'verify_private_bucket',verify)


@pytest.mark.parametrize('endpoint',[None,'https://objects.example.test'])
def test_default_aws_and_explicit_https_are_valid_actual_sdk_clients(sdk,monkeypatch,endpoint):
    stub_privacy(monkeypatch)
    settings=storage_settings(endpoint);settings.validate_environment('production')
    storage=create_object_storage(settings,1024)
    try:
        assert urlsplit(storage.client.meta.endpoint_url).scheme=='https'
        if endpoint is not None:assert storage.client.meta.endpoint_url==endpoint
    finally:storage.close()


def test_application_https_wins_over_all_sdk_endpoint_sources(sdk,monkeypatch):
    with http_peer() as (endpoint,received):
        configure_override('all_sources',endpoint,sdk,monkeypatch)
        stub_privacy(monkeypatch)
        settings=storage_settings('https://objects.example.test');settings.validate_environment('production')
        storage=create_object_storage(settings,1024)
        try:assert storage.client.meta.endpoint_url=='https://objects.example.test'
        finally:storage.close()
        assert received==[]


def test_only_explicit_testing_exception_can_use_loopback_http(sdk,monkeypatch):
    with http_peer() as (endpoint,received):
        settings=storage_settings(endpoint,allow_insecure_local_test=True)
        settings.validate_environment('testing')
        storage=create_object_storage(settings,1024)
        try:assert storage.client.meta.endpoint_url==endpoint
        finally:storage.close()
        assert received==['GET','GET']  # Actual SDK privacy requests, intentionally test-only.
        before=list(received)
        for environment in ('production','staging'):
            with pytest.raises(StorageConfigurationError):settings.validate_environment(environment)
        with pytest.raises(StorageConfigurationError):storage_settings(endpoint).validate_environment('testing')
        assert received==before


def test_testing_does_not_implicitly_allow_sdk_http_override(sdk,monkeypatch):
    with http_peer() as (endpoint,received):
        configure_override('service_environment',endpoint,sdk,monkeypatch)
        stub_privacy(monkeypatch)
        settings=storage_settings();settings.validate_environment('testing')
        storage=create_object_storage(settings,1024)
        try:assert urlsplit(storage.client.meta.endpoint_url).scheme=='https'
        finally:storage.close()
        assert received==[]
