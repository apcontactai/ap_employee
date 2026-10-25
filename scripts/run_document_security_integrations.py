"""Run real isolated Slice 2 integrations on Windows with unprivileged WSL.

Requires the official, digest-verified packages and signed ClamAV databases in
the user's WSL cache. No installation, system service, firewall change, default
credential, production endpoint or primary database is used. See operations doc.
"""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys
from tempfile import TemporaryDirectory
from uuid import uuid4

REPOSITORY = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPOSITORY))

START = r'''
import base64,hashlib,json,os,pathlib,resource,shutil,socket,subprocess,sys,tempfile,time
payload=json.load(sys.stdin)
assert os.getuid()!=0
cache=pathlib.Path.home()/'.cache'/'ap-employee-slice2-test'
packages={
 'clamav.deb':'28d6efc5b4423e7830c3559339552eb53870a9eac51ac4efb37d60530d329886',
 'rustfs.deb':'e600177ee71b6a847b7d13016034a3bdc3d41df2262a18fa999061bb945c6524'}
for name,digest in packages.items():
 assert hashlib.file_digest((cache/name).open('rb'),'sha256').hexdigest()==digest
assert (cache/'definitions/main.cvd').is_file() and (cache/'definitions/daily.cvd').is_file()
root=pathlib.Path(tempfile.mkdtemp(prefix='run-',dir=cache));root.chmod(0o700)
processes=[]
def limits():
 resource.setrlimit(resource.RLIMIT_CORE,(0,0))
 resource.setrlimit(resource.RLIMIT_NOFILE,(256,256))
 resource.setrlimit(resource.RLIMIT_AS,(8*1024**3,8*1024**3))
def port():
 with socket.socket() as s:s.bind(('127.0.0.1',0));return s.getsockname()[1]
try:
 for name in ('clamav','rustfs'):
  subprocess.run(['dpkg-deb','-x',str(cache/(name+'.deb')),str(root/name)],check=True,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
 base=root/'clamav/usr/local';clamd=base/'sbin/clamd';rustfs=root/'rustfs/usr/bin/rustfs'
 tls=root/'tls';tls.mkdir(mode=0o700)
 subprocess.run(['openssl','req','-x509','-newkey','rsa:2048','-nodes','-days','1',
  '-subj','/CN=localhost','-addext','subjectAltName=DNS:localhost,IP:127.0.0.1',
  '-addext','basicConstraints=critical,CA:TRUE','-keyout',str(tls/'rustfs_key.pem'),
  '-out',str(tls/'rustfs_cert.pem')],check=True,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
 (tls/'rustfs_key.pem').chmod(0o600)
 data=root/'data';data.mkdir(mode=0o700)
 scan_tmp=root/'scanner-tmp';scan_tmp.mkdir(mode=0o700)
 scanner_port,store_port=port(),port()
 config=root/'clamd.conf'
 config.write_text(f'Foreground yes\nDatabaseDirectory {cache/"definitions"}\nCVDCertsDirectory {base/"etc/certs"}\nTCPSocket {scanner_port}\nTCPAddr 127.0.0.1\nMaxThreads 1\nMaxQueue 2\nStreamMaxLength 20M\nMaxFileSize 20M\nMaxScanSize 25M\nMaxFiles 128\nMaxRecursion 16\nMaxScanTime 10000\nReadTimeout 10\nCommandReadTimeout 5\nSendBufTimeout 5000\nSelfCheck 0\nTemporaryDirectory {scan_tmp}\nBytecode no\nAlertExceedsMax yes\n')
 common={'PATH':'/usr/bin:/bin','HOME':str(root),'LANG':'C.UTF-8','TZ':'UTC'}
 env=dict(common,LD_LIBRARY_PATH=str(base/'lib')+':'+str(base/'lib64'),CVD_CERTS_DIR=str(base/'etc/certs'))
 for binary,args,environment in (
  (clamd,['--config-file='+str(config)],env),
  (rustfs,[str(data)],dict(common,RUSTFS_ADDRESS='127.0.0.1:'+str(store_port),RUSTFS_CONSOLE_ENABLE='false',
   RUSTFS_ACCESS_KEY=payload['access'],RUSTFS_SECRET_KEY=payload['secret'],
   RUSTFS_SSE_S3_MASTER_KEY=base64.b64encode(os.urandom(32)).decode(),RUSTFS_TLS_PATH=str(tls),
   RUSTFS_CHECK_UPDATE='false',RUSTFS_OBS_TRACES_EXPORT_ENABLED='false',RUSTFS_OBS_METRICS_EXPORT_ENABLED='false',
   RUSTFS_OBS_LOGS_EXPORT_ENABLED='false',RUSTFS_OBS_LOGGER_LEVEL='error',TOKIO_WORKER_THREADS='2'))):
  p=subprocess.Popen([str(binary),*args],cwd=root,env=environment,stdout=subprocess.DEVNULL,
    stderr=subprocess.DEVNULL,start_new_session=True,preexec_fn=limits)
  processes.append({'pid':p.pid,'binary':str(binary)})
  for _ in range(600):
   if p.poll() is not None:raise RuntimeError('LOCAL_SERVICE_STARTUP')
   try:
    with socket.create_connection(('127.0.0.1',scanner_port if binary==clamd else store_port),timeout=.2):pass
    break
   except OSError:time.sleep(.1)
  else:raise RuntimeError('LOCAL_SERVICE_DEADLINE')
 print(json.dumps({'root':str(root),'processes':processes,'scanner_port':scanner_port,'store_port':store_port,
   'certificate':(tls/'rustfs_cert.pem').read_text()}))
except BaseException:
 for process in processes:
  try:os.kill(process['pid'],15)
  except ProcessLookupError:pass
 shutil.rmtree(root)
 raise
'''

STOP = r'''
import json,os,pathlib,shutil,sys,time
value=json.load(sys.stdin)
cache=(pathlib.Path.home()/'.cache'/'ap-employee-slice2-test').resolve()
root=pathlib.Path(value['root']).resolve()
assert root.parent==cache and root.name.startswith('run-') and root.stat().st_uid==os.getuid()
for process in value['processes']:
 pid=process['pid'];exe=pathlib.Path('/proc')/str(pid)/'exe'
 if exe.exists():
  assert exe.resolve()==pathlib.Path(process['binary']).resolve() and exe.resolve().is_relative_to(root)
  os.kill(pid,15)
  for _ in range(100):
   if not exe.exists():break
   time.sleep(.05)
  if exe.exists():os.kill(pid,9)
shutil.rmtree(root)
print('Isolated test services stopped; ephemeral keys and data removed.')
'''


def _wsl(code, payload, timeout):
    result = subprocess.run(['wsl', '-d', 'Ubuntu-24.04', '--exec', 'python3', '-c', code],
        input=json.dumps(payload), capture_output=True, text=True, timeout=timeout)
    if result.returncode:
        # Third-party output could contain config; never echo it.
        raise RuntimeError('LOCAL_SECURITY_INTEGRATION_UNAVAILABLE')
    return result.stdout


@contextmanager
def services():
    access, secret = secrets.token_hex(16), secrets.token_urlsafe(40)
    value = json.loads(_wsl(START, {'access': access, 'secret': secret}, 150))
    previous = dict(os.environ)
    try:
        with TemporaryDirectory(prefix='ap-employee-security-ca-') as directory:
            ca = Path(directory)/'local-test-ca.pem'
            ca.write_text(value['certificate'], encoding='ascii')
            os.environ.update(TEST_DOCUMENT_STORE_ENDPOINT='https://localhost:'+str(value['store_port']),
                TEST_DOCUMENT_STORE_BUCKET='slice2-'+uuid4().hex,TEST_DOCUMENT_STORE_ACCESS_KEY_ID=access,
                TEST_DOCUMENT_STORE_SECRET_ACCESS_KEY=secret,TEST_DOCUMENT_STORE_CA_BUNDLE=str(ca),
                TEST_DOCUMENT_SCANNER_PORT=str(value['scanner_port']))
            import boto3
            from botocore.config import Config
            client=boto3.client('s3',endpoint_url=os.environ['TEST_DOCUMENT_STORE_ENDPOINT'],
                aws_access_key_id=access,aws_secret_access_key=secret,region_name='us-east-1',verify=str(ca),
                config=Config(signature_version='s3v4',s3={'addressing_style':'path'},retries={'total_max_attempts':1},
                    connect_timeout=3,read_timeout=10))
            try:
                client.create_bucket(Bucket=os.environ['TEST_DOCUMENT_STORE_BUCKET'])
                yield
            finally:client.close()
    finally:
        os.environ.clear();os.environ.update(previous)
        _wsl(STOP,value,30)


def main():
    from dotenv import dotenv_values
    from tests.test_m4_intake_postgresql import safe_urls,ROLES
    values=dotenv_values(Path.home()/'.codex'/'.env')
    for key in ROLES:
        if values.get(key):os.environ[key]=values[key]
    safe_urls()  # All seven live identities before any service/test mutation.
    import pytest
    with services():
        return pytest.main(['tests/test_m4_security_adapters.py',
            'tests/test_m4_document_security_postgresql.py',
            'tests/test_m4_security_real_integrations.py','-q','--tb=short'])


if __name__=='__main__':
    try:raise SystemExit(main())
    except Exception:
        print('LOCAL_SECURITY_INTEGRATION_UNAVAILABLE',file=sys.stderr)
        raise SystemExit(1) from None
