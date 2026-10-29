"""Accepted human review/history assertions replayed at 0033, both owner profiles."""

import pytest
from tests import test_m4_document_review_postgresql as accepted
from tests.test_review_runtime_authority_postgresql import (
    pg as repair_pg,
    work,
    profile,
    source,
)
from tests.test_m4_document_review_postgresql import client
from tests.test_m4_intake_channels_postgresql import migrate, HEAD, PARENT


@pytest.fixture(scope="module")
def pg():
    original = repair_pg.__wrapped__()
    p = next(original)
    migrate("upgrade", HEAD)
    try:
        yield p
    finally:
        migrate("downgrade", PARENT)
        with pytest.raises(StopIteration):
            next(original)


@pytest.fixture(autouse=True)
def accepted_owner_profile(profile):
    yield profile


# Lifecycle is exercised separately with frozen 0032 restoration. The old
# postgres-is-contamination case is superseded by accepted 0032 owner profiles.
for name, check in vars(accepted).items():
    if name.startswith("test_") and name not in {
        "test_empty_migration_lifecycle",
        "test_authority_contamination_fails_closed",
        "test_populated_downgrade_refuses_and_preserves_history",
    }:
        globals()[name] = check


@pytest.mark.parametrize(
    "contamination",
    [
        "owner",
        "superuser",
        "bypassrls",
        "membership",
        "schema_create",
        "worker_grant",
        "rls",
        "extra_head_update",
        "worker_login_grant",
        "api_role_member",
        "extra_policy",
    ],
)
def test_retained_authority_contamination(pg, work, source, contamination):
    # Only the obsolete postgres-is-contamination case is replaced. Every
    # remaining accepted defensive case runs unchanged under both profiles.
    accepted.test_authority_contamination_fails_closed(pg, work, source, contamination)
