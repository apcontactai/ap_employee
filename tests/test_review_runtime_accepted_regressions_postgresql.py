"""Replay accepted Slice 4 assertions at 0032 under both allowed DB owners.

The old migration lifecycle and postgres-is-contamination case are superseded
by the repair's explicit lifecycle and owner-profile matrix. All other accepted
assertions, including exact schema/authority equality, run unchanged.
"""
import pytest
from sqlalchemy import text

from tests import test_m4_document_review_postgresql as accepted
from tests.test_review_runtime_authority_postgresql import pg, work, profile, source
from tests.test_m4_document_review_postgresql import client


@pytest.fixture(autouse=True)
def supported_owner_profile(pg, profile):
    with pg.migration.connect() as connection:
        assert connection.scalar(text("SELECT version_num FROM alembic_version")) == "0032_review_runtime_authority"
    yield profile
    with pg.migration.connect() as connection:
        assert connection.scalar(text("SELECT version_num FROM alembic_version")) == "0032_review_runtime_authority"


for name, check in vars(accepted).items():
    if name.startswith("test_") and name not in {
        "test_empty_migration_lifecycle", "test_authority_contamination_fails_closed",
    }:
        globals()[name] = check
