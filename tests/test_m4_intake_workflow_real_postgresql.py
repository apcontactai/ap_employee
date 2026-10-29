"""Full channel seams with real private HTTPS/SSE storage, ClamAV and local OCR.

Email delivery and machine OIDC transport are controlled fixtures here. Their
external Gmail/Auth0 qualification remains separately recorded Slice 5 evidence.
"""
import pytest
from tests import test_m4_intake_workflow_postgresql as workflow
from tests.test_m4_intake_workflow_postgresql import pg, work, crypto
from tests.test_m4_security_real_integrations import real_storage, real_scanner


@pytest.mark.parametrize("channel", ["WEB", "EMAIL", "API"])
def test_real_storage_scan_understanding_to_explicit_human_promotion(
    pg, work, crypto, monkeypatch, real_storage, real_scanner, channel
):
    work.storage = real_storage
    work.scanner = real_scanner
    workflow.test_channel_to_durable_workers_real_local_candidates_review_and_promotion(
        pg, work, crypto, monkeypatch, channel)
