"""One purpose-authorized understanding process; python -m app.understanding_worker.

Reuses M3's bounded engine, signals, cancellation, health, safe logging and
reconnect/backoff runtime. No AP adapter is called by this process's operations.
"""
import logging
import signal

from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.worker import ControlledWorker, HealthState, WorkerStartupError


class UnderstandingWorker(ControlledWorker):
    _application_name_prefix = "ap_understanding:"

    def __init__(self):
        super().__init__()
        try:
            from app.understanding.local import LocalProvider,LocalSettings
            from app.storage.configuration import load_storage_settings,create_object_storage
            from app.storage.local import LocalFilesystemDocumentStorage
            from app.services import document_understanding
            self.operations = document_understanding
            self.provider=LocalProvider(LocalSettings())
            storage=load_storage_settings(self.settings.app_environment)
            self.storage=(create_object_storage(storage,self.settings.max_document_size_bytes) if storage.backend=='s3'
                else LocalFilesystemDocumentStorage(self.settings.document_storage_root,self.settings.max_document_size_bytes))
            self._pending_result=None
        except Exception:
            self.engine.dispose()
            raise

    def _bind(self,db):
        result=self.operations.understanding_context(db)
        if (not isinstance(result,dict) or result.get('service_identity_id')!=str(self.expected_identity)
                or result.get('organization_id')!=str(self.expected_organization)
                or result.get('purpose')!='DOCUMENT_UNDERSTANDING' or result.get('pipeline_version')!=1):
            raise WorkerStartupError('UNDERSTANDING_IDENTITY_CHANGED')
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
                    raise WorkerStartupError('UNDERSTANDING_DATABASE_IDENTITY')
                for table in ('document_understanding_requests','document_understanding_attempts','document_understanding_state'):
                    if db.scalar(text("SELECT relrowsecurity AND relforcerowsecurity AND pg_get_userbyid(relowner)='ap_employee_migration' AND NOT has_table_privilege(session_user,oid,'INSERT,UPDATE,DELETE,TRUNCATE') FROM pg_class WHERE oid=to_regclass(:table)"),{'table':'public.'+table}) is not True:
                        raise WorkerStartupError('UNDERSTANDING_SCHEMA')
                for signature in ('understanding_context()','understanding_claim()','understanding_finish(uuid,uuid,integer,text,integer,jsonb)','understanding_reconcile(uuid,uuid)','understanding_recover()'):
                    if db.scalar(text("SELECT prosecdef AND provolatile='v' AND proparallel='u' AND pg_get_userbyid(proowner)='ap_employee_execution_owner' AND proconfig=ARRAY['search_path=pg_catalog, ap_execution, pg_temp'] AND has_function_privilege(session_user,oid,'EXECUTE') AND NOT EXISTS(SELECT 1 FROM aclexplode(coalesce(proacl,acldefault('f',proowner))) a WHERE a.grantee=0) FROM pg_proc WHERE oid=to_regprocedure(:sig)"),{'sig':'ap_execution.'+signature}) is not True:
                        raise WorkerStartupError('UNDERSTANDING_SCHEMA')
                db.rollback()
            self._started=True
            self.health.state=HealthState.STOPPING if self.stop.is_set() else HealthState.IDLE
            self._event('UNDERSTANDING_IDENTITY_VERIFIED')
        finally:self._release()

    def _reconcile(self,claim):
        with self.sessions() as db:
            try:
                self._prepare(db)
                result=self.operations.reconcile_understanding(db,claim=claim)
                db.commit()
            finally:self._release()
        if (not isinstance(result,dict) or result.get('run_id')!=str(claim.run_id)
                or result.get('result_kind') not in ('RECORDED','LIVE_CLAIM','EXPIRED_CLAIM','NOT_COMMITTED')):
            raise WorkerStartupError('UNDERSTANDING_RECONCILIATION')
        try:
            model=self.operations.Recorded if result['result_kind']=='RECORDED' else self.operations.Unfinished
            model.model_validate(result)
        except ValueError:raise WorkerStartupError('UNDERSTANDING_RECONCILIATION') from None
        return result['result_kind']

    def _finalize(self,claim):
        with self.sessions() as db:
            try:
                self._prepare(db)
                result=self.operations.finish_understanding(db,claim=claim,result=self._pending_result,
                    verified_hash=claim.content_sha256,verified_size=claim.size_bytes)
                db.commit()
            except DBAPIError as error:
                if getattr(getattr(error.orig,'diag',None),'message_primary',None)=='UNDERSTANDING_FENCE':
                    db.rollback()
                    self._reconcile(claim)  # Fresh transaction; bounded stale evidence derives from durable Run/lease truth.
                    self._pending=self._pending_result=None
                    self._event('UNDERSTANDING_STALE_RESULT',claim)
                    return 'STALE_UNDERSTANDING'
                raise
            finally:self._release()
        if not isinstance(result,dict) or result.get('result_kind')!='RECORDED' or result.get('run_id')!=str(claim.run_id):
            raise WorkerStartupError('UNDERSTANDING_RESULT')
        try:self.operations.Recorded.model_validate(result)
        except ValueError:raise WorkerStartupError('UNDERSTANDING_RESULT') from None
        self._pending=self._pending_result=None
        self.health.state=HealthState.IDLE
        self._event('UNDERSTANDING_RECORDED',claim)
        return 'RECORDED'

    def _execute(self,claim):
        from app.understanding.contract import failure,Understanding
        from app.understanding.local import ProviderCancelled
        from app.storage.verification import verified_spool
        from app.storage.local import DocumentIntegrityError,DocumentTooLargeError
        from app.storage.s3 import StorageUnavailableError
        self.health.state=HealthState.EXECUTING
        self._event('UNDERSTANDING_STARTED',claim)
        # No Session or open transaction exists during either storage/understanding I/O.
        try:
            with verified_spool(self.storage,claim.storage_reference,expected_size=claim.size_bytes,
                                expected_sha256=claim.content_sha256) as source:
                self._pending_result=Understanding.model_validate(self.provider.understand(source,content_type=claim.content_type))
        except ProviderCancelled:
            self._event('UNDERSTANDING_SHUTDOWN_PROVIDER_CANCELLED',claim)
            return 'STOPPING'
        except (DocumentIntegrityError,DocumentTooLargeError):
            self._pending_result=failure('STORAGE_INTEGRITY')
        except TimeoutError:self._pending_result=failure('PROVIDER_TIMEOUT')
        except ConnectionError:self._pending_result=failure('PROVIDER_UNAVAILABLE')
        except (StorageUnavailableError,OSError):
            self._pending_result=failure('STORAGE_UNAVAILABLE')
        except ValueError:self._pending_result=failure('PROVIDER_RESPONSE_INVALID')
        except Exception:self._pending_result=failure('PROVIDER_ERROR')
        return self._finalize(claim)

    def _cancel_active(self):
        super()._cancel_active()
        # Same bounded shutdown grace as DB cancellation. An interrupted local
        # provider leaves the committed claim for objective expiry/recovery.
        self.provider.cancel()

    def run_once(self):
        try:
            return self._run_cycle()
        except DBAPIError as error:
            if self.stop.is_set() and getattr(error.orig,'sqlstate',None)=='57014':
                # Context managers have rolled back the cancelled transaction.
                # A committed claim remains objectively recoverable; shutdown
                # cancellation is never a understanding observation or AP failure.
                self._event('UNDERSTANDING_SHUTDOWN_QUERY_CANCELLED',self._pending)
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
                self.operations.recover_understanding(db)
                db.commit()
            finally:self._release()
        if self.stop.is_set():return 'STOPPING'
        with self.sessions() as db:
            try:
                self._prepare(db)
                if self.stop.is_set():return 'STOPPING'
                claim=self.operations.claim_understanding(db)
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
    try:worker=UnderstandingWorker()
    except Exception:
        logging.getLogger('ap_employee.understanding_worker').error('{"event":"UNDERSTANDING_CONFIGURATION_INVALID"}')
        return 1
    previous={}
    for name in ('SIGINT','SIGTERM','SIGBREAK'):
        sig=getattr(signal,name,None)
        if sig is not None:previous[sig]=signal.signal(sig,lambda *_:worker.request_stop())
    try:return worker.run()
    finally:
        for sig,handler in previous.items():signal.signal(sig,handler)


if __name__=='__main__':raise SystemExit(main())
