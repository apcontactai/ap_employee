"""Real private S3/TLS/SSE + ClamAV after actual service canonical intake."""

import os
import pytest
from sqlalchemy import text
from tests.test_m4_intake_channels_postgresql import (
    pg,
    work,
    runtime,
    submit,
    email_worker,
    message,
    PDF,
    counts,
)
from tests.test_m4_security_real_integrations import real_storage, real_scanner


@pytest.mark.parametrize("work", ["scanner_A2"], indirect=True)
@pytest.mark.parametrize("channel", ["EMAIL", "API"])
def test_actual_channel_private_storage_scan_and_no_financial_consequence(
    pg, work, monkeypatch, real_storage, real_scanner, channel
):
    from app.core.config import get_settings
    from app.scan_worker import ScanWorker

    work.storage = real_storage
    intake_worker = None
    service = None
    scanner = None
    try:
        if channel == "EMAIL":
            intake_worker = email_worker(
                pg, work, raw=message([("invoice.pdf", "application/pdf", PDF)])
            )
            intake_worker.discover()
            assert intake_worker.run_once()["job_status"] == "COMPLETED"
        else:
            service = runtime(pg, work)
            assert submit(service, work)["status"] == "QUARANTINED"
        monkeypatch.setenv(
            "WORKER_DATABASE_URL", os.environ["TEST_WORKER_A2_DATABASE_URL"]
        )
        monkeypatch.setenv("WORKER_SERVICE_IDENTITY_ID", str(work.ids["A2"]))
        monkeypatch.setenv("WORKER_ORGANIZATION_ID", str(work.org))
        monkeypatch.setenv("DOCUMENT_STORE_BACKEND", "local")
        get_settings.cache_clear()
        scanner = ScanWorker()
        scanner.storage = real_storage
        scanner.scanner = real_scanner
        assert scanner.run_once() == "RECORDED"
        with pg.engine.connect() as db:
            db.execute(
                text("SELECT set_config('app.current_organization_id',:org,true)"),
                {"org": str(work.org)},
            )
            assert (
                db.scalar(text("SELECT status FROM document_security_state"))
                == "RELEASED"
            )
            assert (
                db.scalar(text("SELECT count(*) FROM document_security_assessments"))
                == 1
            )
        c = counts(pg, work)
        assert c["documents"] == c["document_scan_requests"] == 1
        assert c["invoices"] == c["invoice_versions"] == c["document_promotions"] == 0
    finally:
        if scanner:
            scanner.close()
        if service:
            service.close()
        if intake_worker:
            intake_worker.close()
        get_settings.cache_clear()
