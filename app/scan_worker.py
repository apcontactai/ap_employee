"""One purpose-authorized scanner per process; python -m app.scan_worker.

Reuses M3's bounded engine, signals, cancellation, health, safe logging and
reconnect/backoff runtime. No AP adapter is called by this process's operations.
"""
import logging
import signal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.worker import ControlledWorker, HealthState, WorkerStartupError


class ScannerSettings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="DOCUMENT_SCANNER_",env_file=".env",extra="ignore",hide_input_in_errors=True)
    host: str = "127.0.0.1"
    port: int = Field(3310,ge=1,le=65535)
    timeout_seconds: float = Field(30,ge=1,le=60,allow_inf_nan=False)
    connect_timeout_seconds: float = Field(3,ge=0.1,le=10,allow_inf_nan=False)


class ScanWorker(ControlledWorker):
    _application_name_prefix = "ap_employee_document_scanner:"

    def __init__(self):
        super().__init__()
        try:
            from app.scanning.clamav import ClamAVScanner
            from app.storage.configuration import load_storage_settings,create_object_storage
            from app.storage.local import LocalFilesystemDocumentStorage
            from app.services import document_security
            self.operations = document_security
            config=ScannerSettings()
            self.scanner=ClamAVScanner(host=config.host,port=config.port,timeout_seconds=config.timeout_seconds,
                connect_timeout_seconds=config.connect_timeout_seconds,max_bytes=self.settings.max_document_size_bytes)
            storage=load_storage_settings(self.settings.app_environment)
            self.storage=(create_object_storage(storage,self.settings.max_document_size_bytes) if storage.backend=='s3'
                else LocalFilesystemDocumentStorage(self.settings.document_storage_root,self.settings.max_document_size_bytes))
            self._pending_result=None
        except Exception:
            self.engine.dispose()
            raise

    def _bind(self,db):
        result=self.operations.scan_context(db)
        if (not isinstance(result,dict) or result.get('service_identity_id')!=str(self.expected_identity)
                or result.get('organization_id')!=str(self.expected_organization)
                or result.get('purpose')!='DOCUMENT_SECURITY_SCAN' or result.get('policy_version')!=1):
            raise WorkerStartupError('SCAN_IDENTITY_CHANGED')
        return self.expected_organization

    def startup(self):
        from sqlalchemy.engine import make_url
        try:
            with self.sessions() as db:
                db.execute(text('SET TRANSACTION READ ONLY'))
                self._prepare(db)
                configured=make_url(self.settings.require_worker_configuration()[0])
                actual=db.execute(text("SELECT current_database(),session_user,current_user,inet_server_port(),current_setting('transaction_isolation')")).one()
                if actual!=(configured.database,configured.username,configured.username,configured.port or 5432,'read committed'):
                    raise WorkerStartupError('SCAN_DATABASE_IDENTITY')
                for table in ('document_scan_requests','document_security_assessments','document_security_state'):
                    if db.scalar(text("SELECT relrowsecurity AND relforcerowsecurity AND pg_get_userbyid(relowner)='ap_employee_migration' AND NOT has_table_privilege(session_user,oid,'INSERT,UPDATE,DELETE,TRUNCATE') FROM pg_class WHERE oid=to_regclass(:table)"),{'table':'public.'+table}) is not True:
                        raise WorkerStartupError('SCAN_SCHEMA')
                for signature in ('scan_context()','scan_claim()','scan_finish(uuid,uuid,integer,text,integer,text,text,text,text,timestamptz)','scan_reconcile(uuid,uuid)','scan_recover()'):
                    if db.scalar(text("SELECT prosecdef AND provolatile='v' AND proparallel='u' AND pg_get_userbyid(proowner)='ap_employee_execution_owner' AND proconfig=ARRAY['search_path=pg_catalog, ap_execution, pg_temp'] AND has_function_privilege(session_user,oid,'EXECUTE') AND NOT EXISTS(SELECT 1 FROM aclexplode(coalesce(proacl,acldefault('f',proowner))) a WHERE a.grantee=0) FROM pg_proc WHERE oid=to_regprocedure(:sig)"),{'sig':'ap_execution.'+signature}) is not True:
                        raise WorkerStartupError('SCAN_SCHEMA')
                db.rollback()
            self._started=True
            self.health.state=HealthState.STOPPING if self.stop.is_set() else HealthState.IDLE
            self._event('SCAN_IDENTITY_VERIFIED')
        finally:self._release()

    def _reconcile(self,claim):
        with self.sessions() as db:
            try:
                self._prepare(db)
                result=self.operations.reconcile_scan(db,claim=claim)
                db.commit()
            finally:self._release()
        if (not isinstance(result,dict) or result.get('run_id')!=str(claim.run_id)
                or result.get('result_kind') not in ('RECORDED','LIVE_CLAIM','EXPIRED_CLAIM','NOT_COMMITTED')):
            raise WorkerStartupError('SCAN_RECONCILIATION')
        try:
            model=self.operations.ScanRecorded if result['result_kind']=='RECORDED' else self.operations.ScanUnfinished
            model.model_validate(result)
        except ValueError:raise WorkerStartupError('SCAN_RECONCILIATION') from None
        return result['result_kind']

    def _finalize(self,claim):
        with self.sessions() as db:
            try:
                self._prepare(db)
                result=self.operations.finish_scan(db,claim=claim,result=self._pending_result,
                    verified_hash=claim.content_sha256,verified_size=claim.size_bytes)
                db.commit()
            except DBAPIError as error:
                if getattr(getattr(error.orig,'diag',None),'message_primary',None)=='SCAN_FENCE':
                    self._pending=self._pending_result=None
                    self._event('SCAN_STALE_RESULT',claim)
                    return 'STALE_SCAN'
                raise
            finally:self._release()
        if not isinstance(result,dict) or result.get('result_kind')!='RECORDED' or result.get('run_id')!=str(claim.run_id):
            raise WorkerStartupError('SCAN_RESULT')
        try:self.operations.ScanRecorded.model_validate(result)
        except ValueError:raise WorkerStartupError('SCAN_RESULT') from None
        self._pending=self._pending_result=None
        self.health.state=HealthState.IDLE
        self._event('SCAN_RECORDED',claim)
        return 'RECORDED'

    def _execute(self,claim):
        from app.scanning.base import ScanOutcome,ScanResult
        from app.storage.verification import verified_spool
        from app.storage.local import DocumentIntegrityError,DocumentTooLargeError
        from app.storage.s3 import StorageUnavailableError
        self.health.state=HealthState.EXECUTING
        self._event('SCAN_STARTED',claim)
        # No Session or open transaction exists during either storage/scanner I/O.
        try:
            with verified_spool(self.storage,claim.storage_reference,expected_size=claim.size_bytes,
                                expected_sha256=claim.content_sha256) as source:
                self._pending_result=self.scanner.scan(source)
        except (DocumentIntegrityError,DocumentTooLargeError):
            self._pending_result=ScanResult(ScanOutcome.TECHNICAL_ERROR,'STORAGE_INTEGRITY')
        except (StorageUnavailableError,OSError):
            self._pending_result=ScanResult(ScanOutcome.TECHNICAL_ERROR,'STORAGE_UNAVAILABLE')
        return self._finalize(claim)

    def run_once(self):
        try:
            return self._run_cycle()
        except DBAPIError as error:
            if self.stop.is_set() and getattr(error.orig,'sqlstate',None)=='57014':
                # Context managers have rolled back the cancelled transaction.
                # A committed claim remains objectively recoverable; shutdown
                # cancellation is never a scanner observation or AP failure.
                self._event('SCAN_SHUTDOWN_QUERY_CANCELLED',self._pending)
                return 'STOPPING'
            raise

    def _run_cycle(self):
        if self.stop.is_set():return 'STOPPING'
        if not self._started:self.startup()
        if self.stop.is_set():return 'STOPPING'
        if self._pending is not None:
            claim=self._pending
            result=self._reconcile(claim)
            if result=='LIVE_CLAIM':
                if self._pending_result is not None:return self._finalize(claim)
                if self._claim_commit_uncertain:
                    self._claim_commit_uncertain=False
                    return self._execute(claim)
            self._pending=self._pending_result=None
            return 'CLAIM_NOT_COMMITTED' if result=='NOT_COMMITTED' else result
        with self.sessions() as db:
            try:
                self._prepare(db)
                if self.stop.is_set():return 'STOPPING'
                self.operations.recover_scan(db)
                db.commit()
            finally:self._release()
        if self.stop.is_set():return 'STOPPING'
        with self.sessions() as db:
            try:
                self._prepare(db)
                if self.stop.is_set():return 'STOPPING'
                claim=self.operations.claim_scan(db)
                self._pending=claim
                self._claim_commit_uncertain=claim is not None
                db.commit()
                self._claim_commit_uncertain=False
            finally:self._release()
        if claim is None:
            self._event('NO_WORK')
            return 'NO_WORK'
        self._event('CLAIM_COMMITTED',claim)
        return self._execute(claim)

    def close(self):
        try:
            if hasattr(self.storage,'close'):self.storage.close()
        finally:super().close()


def main():
    logging.basicConfig(level=logging.INFO,format='%(message)s')
    try:worker=ScanWorker()
    except Exception:
        logging.getLogger('ap_employee.scan_worker').error('{"event":"SCAN_CONFIGURATION_INVALID"}')
        return 1
    previous={}
    for name in ('SIGINT','SIGTERM','SIGBREAK'):
        sig=getattr(signal,name,None)
        if sig is not None:previous[sig]=signal.signal(sig,lambda *_:worker.request_stop())
    try:return worker.run()
    finally:
        for sig,handler in previous.items():signal.signal(sig,handler)


if __name__=='__main__':raise SystemExit(main())
