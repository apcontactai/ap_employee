"""Malformed worker configuration must fail before engine creation or I/O."""
from uuid import uuid4

import pytest

from app.core.config import Settings
from app.worker import ControlledWorker, WorkerStartupError
from app.scan_worker import ScanWorker
from app.understanding_worker import UnderstandingWorker


@pytest.mark.parametrize("worker", [ControlledWorker, ScanWorker, UnderstandingWorker])
@pytest.mark.parametrize("host", ["bad host", "bad\u00a0host", "bad\x7fhost"])
def test_malformed_hostname_never_reaches_driver_setup(monkeypatch, worker, host):
    settings = Settings(_env_file=None, app_environment="testing", database_url="sqlite+pysqlite://",
        worker_database_url=f"postgresql+psycopg://synthetic_worker@{host}/ap_employee_test",
        worker_service_identity_id=uuid4(), worker_organization_id=uuid4())
    monkeypatch.setattr("app.worker.get_settings", lambda: settings)
    def forbidden(*args, **kwargs):
        raise AssertionError("ENGINE_CREATION_FORBIDDEN")
    monkeypatch.setattr("app.worker.create_engine", forbidden)
    with pytest.raises(WorkerStartupError, match="^WORKER_CONFIGURATION$"):
        worker()
