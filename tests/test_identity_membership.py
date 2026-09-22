from io import StringIO
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import create_engine, select, text
from sqlalchemy.exc import IntegrityError

from app.core.config import Settings, get_settings
from app.domain.enums import MembershipStatus
from app.domain.models import ExternalHumanIdentity, OrganizationMembership
from app.main import app


def url(tenant, organization_id=None):
    return f"/api/v1/organizations/{organization_id or tenant.organization_one_id}/vendors"


@pytest.mark.parametrize("identity", [None, "invalid", str(uuid4())])
def test_missing_malformed_unknown_identity(api_context, seeded_tenant, identity):
    headers = seeded_tenant.headers_for_one()
    if identity is None:
        headers.pop("X-User-ID")
    else:
        headers["X-User-ID"] = identity
    assert api_context.client.get(url(seeded_tenant), headers=headers).status_code == 401


def test_organization_mismatch(api_context, seeded_tenant):
    assert api_context.client.get(
        url(seeded_tenant), headers=seeded_tenant.headers_for_two()
    ).status_code == 403


@pytest.mark.parametrize("inactive", [False, True])
def test_membership_required_despite_legacy_association(api_context, seeded_tenant, inactive):
    with api_context.session_factory() as session:
        membership = session.scalar(select(OrganizationMembership).where(
            OrganizationMembership.user_id == seeded_tenant.user_one_id
        ))
        if inactive:
            membership.status = MembershipStatus.INACTIVE
        else:
            session.delete(membership)
        session.commit()
    headers = {**seeded_tenant.headers_for_one(), "X-Role": "ADMIN",
               "X-Permissions": "*", "X-Is-Admin": "true", "X-Approval-Limit": "999999"}
    assert api_context.client.get(url(seeded_tenant), headers=headers).status_code == 403


def test_active_memberships_in_multiple_organizations(api_context, seeded_tenant, grant_permissions):
    grant_permissions(seeded_tenant.user_one_id, seeded_tenant.organization_one_id, "vendor.read")
    assert api_context.client.get(url(seeded_tenant), headers=seeded_tenant.headers_for_one()).status_code == 200
    headers = {**seeded_tenant.headers_for_one(), "X-Organization-ID": str(seeded_tenant.organization_two_id)}
    target = url(seeded_tenant, seeded_tenant.organization_two_id)
    assert api_context.client.get(target, headers=headers).status_code == 403
    with api_context.session_factory() as session:
        session.add(OrganizationMembership(
            user_id=seeded_tenant.user_one_id, organization_id=seeded_tenant.organization_two_id,
            status=MembershipStatus.ACTIVE,
        ))
        session.commit()
    grant_permissions(seeded_tenant.user_one_id, seeded_tenant.organization_two_id, "vendor.read")
    assert api_context.client.get(target, headers=headers).status_code == 200


@pytest.mark.parametrize("environment,enabled", [
    ("testing", False), ("development", False), ("production", True), ("staging", True),
])
def test_auth_fails_closed(api_context, seeded_tenant, environment, enabled):
    app.dependency_overrides[get_settings] = lambda: Settings(
        _env_file=None, app_environment=environment,
        database_url="postgresql+psycopg://localhost/unused", development_auth_enabled=enabled,
    )
    headers = {**seeded_tenant.headers_for_one(), "X-Role": "ADMIN", "X-Permissions": "*"}
    # Supplying the development-only identity header outside its explicit gate is
    # rejected as an ambiguous/spoofed authentication mechanism.
    assert api_context.client.get(url(seeded_tenant), headers=headers).status_code == 400


def test_development_auth_default(monkeypatch):
    monkeypatch.delenv("DEVELOPMENT_AUTH_ENABLED", raising=False)
    assert not Settings(_env_file=None).development_auth_enabled


def test_nonhuman_id_cannot_authenticate(api_context, seeded_tenant):
    from app.domain.enums import EmployeeType, EmployeeStatus
    from app.domain.models import Employee
    with api_context.session_factory() as session:
        employee = Employee(organization_id=seeded_tenant.organization_one_id, name="Test",
                            employee_type=EmployeeType.ACCOUNTS_PAYABLE, status=EmployeeStatus.ACTIVE)
        session.add(employee)
        session.commit()
        headers = {**seeded_tenant.headers_for_one(), "X-User-ID": str(employee.id)}
    assert api_context.client.get(url(seeded_tenant), headers=headers).status_code == 401


def test_identity_pair_and_membership_uniqueness(api_context, seeded_tenant):
    with api_context.session_factory() as session:
        session.add_all([
            ExternalHumanIdentity(user_id=seeded_tenant.user_one_id, issuer="issuer-a", subject="subject"),
            ExternalHumanIdentity(user_id=seeded_tenant.user_two_id, issuer="issuer-b", subject="subject"),
        ])
        session.commit()
        session.add(ExternalHumanIdentity(user_id=seeded_tenant.user_two_id, issuer="issuer-a", subject="subject"))
        with pytest.raises(IntegrityError):
            session.commit()
        session.rollback()
        session.add(OrganizationMembership(user_id=seeded_tenant.user_one_id,
                    organization_id=seeded_tenant.organization_one_id, status=MembershipStatus.ACTIVE))
        with pytest.raises(IntegrityError):
            session.commit()
        session.rollback()


def test_migration_backfill_and_downgrade_in_memory():
    spec = spec_from_file_location("identity_migration", Path(__file__).resolve().parents[1] /
                                  "alembic/versions/0008_identity_membership_foundation.py")
    migration = module_from_spec(spec)
    spec.loader.exec_module(migration)
    engine = create_engine("sqlite+pysqlite://")
    one, two, organization = uuid4().hex, uuid4().hex, uuid4().hex
    with engine.begin() as connection:
        connection.execute(text("CREATE TABLE organizations (id CHAR(32) PRIMARY KEY)"))
        connection.execute(text("CREATE TABLE users (id CHAR(32) PRIMARY KEY, organization_id CHAR(32), email TEXT)"))
        connection.execute(text("CREATE TABLE audit_events (actor_user_id CHAR(32), evidence TEXT)"))
        connection.execute(text("INSERT INTO organizations VALUES (:id)"), {"id": organization})
        connection.execute(text("INSERT INTO users VALUES (:id, :org, 'same@example.test')"),
                           [{"id": one, "org": organization}, {"id": two, "org": organization}])
        connection.execute(text("INSERT INTO audit_events VALUES (:id, 'preserved')"), {"id": one})
        before = connection.execute(text("SELECT * FROM users ORDER BY id")).all()
        with Operations.context(MigrationContext.configure(connection)):
            migration.upgrade()
            assert connection.execute(text("SELECT user_id, organization_id, status FROM organization_memberships ORDER BY user_id")).all() == [
                (identity, organization, "ACTIVE") for identity in sorted([one, two])
            ]
            assert connection.scalar(text("SELECT COUNT(*) FROM external_human_identities")) == 0
            assert connection.execute(text("SELECT * FROM users ORDER BY id")).all() == before
            migration.downgrade()
        assert connection.execute(text("SELECT * FROM users ORDER BY id")).all() == before
        assert connection.execute(text("SELECT * FROM audit_events")).one() == (one, "preserved")
    engine.dispose()


def test_postgresql_offline_sql(monkeypatch):
    monkeypatch.setenv(
        "MIGRATION_DATABASE_URL", "postgresql+psycopg://localhost/never_connect"
    )
    get_settings.cache_clear()
    try:
        output = StringIO()
        config = Config("alembic.ini", output_buffer=output)
        command.upgrade(config, "0007_orm_schema_alignment:0008_identity_membership", sql=True)
        sql = output.getvalue()
        assert "INSERT INTO organization_memberships" in sql and "FROM users" in sql
        assert "UNIQUE (issuer, subject)" in sql
        assert "CHECK (status IN ('ACTIVE', 'INACTIVE'))" in sql
        assert "INSERT INTO external_human_identities" not in sql
        assert all(operation not in sql for operation in ["DROP TABLE", "DELETE FROM", "TRUNCATE", "ALTER TABLE users"])
        output.seek(0)
        output.truncate(0)
        command.downgrade(config, "0008_identity_membership:0007_orm_schema_alignment", sql=True)
        sql = output.getvalue()
        assert "DROP TABLE external_human_identities" in sql
        assert "DROP TABLE organization_memberships" in sql
        assert "DROP TABLE users" not in sql and "DROP TABLE organizations" not in sql
    finally:
        get_settings.cache_clear()
