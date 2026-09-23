from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

os.environ["APP_ENVIRONMENT"] = "testing"
os.environ["DATABASE_URL"] = "sqlite+pysqlite://"

from app.ai.dependencies import get_extraction_service
from app.ai.extraction import FakeExtractionService
from app.db.base import Base
from app.db.session import get_audit_db, get_db
from app.core.config import Settings, get_settings
from app.domain.enums import MembershipStatus
from app.domain.models import Organization, OrganizationMembership, User
from app.domain.models import Permission, Role, RolePermission, MembershipRoleAssignment
from app.domain.permissions import PermissionCode
from app.main import app
from app.storage.dependencies import get_document_storage
from app.storage.local import LocalFilesystemDocumentStorage


@dataclass(frozen=True)
class SeededTenant:
    organization_one_id: UUID
    organization_two_id: UUID
    user_one_id: UUID
    user_two_id: UUID

    def headers_for_one(self) -> dict[str, str]:
        return {
            "X-Organization-ID": str(self.organization_one_id),
            "X-User-ID": str(self.user_one_id),
        }

    def headers_for_two(self) -> dict[str, str]:
        return {
            "X-Organization-ID": str(self.organization_two_id),
            "X-User-ID": str(self.user_two_id),
        }


@dataclass
class ApiTestContext:
    client: TestClient
    session_factory: sessionmaker[Session]
    storage_root: Path


@pytest.fixture
def api_context(tmp_path: Path) -> ApiTestContext:
    engine = create_engine(
        "sqlite+pysqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )

    @event.listens_for(engine, "connect")
    def enable_foreign_keys(dbapi_connection, _) -> None:
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    Base.metadata.create_all(engine)
    testing_session_factory = sessionmaker(bind=engine, expire_on_commit=False)
    with testing_session_factory.begin() as session:
        session.add_all([Permission(code=code.value) for code in PermissionCode])

    def override_get_db():
        session = testing_session_factory()
        try:
            yield session
        finally:
            session.close()

    def override_get_audit_db():
        session = testing_session_factory()
        try:
            yield session
        finally:
            session.close()

    storage_root = tmp_path / "documents"
    storage = LocalFilesystemDocumentStorage(
        storage_root,
        max_size_bytes=1024 * 1024,
    )

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_audit_db] = override_get_audit_db
    app.dependency_overrides[get_settings] = lambda: Settings(
        _env_file=None, app_environment="testing", database_url="sqlite+pysqlite://",
        development_auth_enabled=True,
    )
    app.dependency_overrides[get_document_storage] = lambda: storage
    app.dependency_overrides[get_extraction_service] = lambda: FakeExtractionService()

    with TestClient(app) as client:
        yield ApiTestContext(
            client=client,
            session_factory=testing_session_factory,
            storage_root=storage_root,
        )

    app.dependency_overrides.clear()
    engine.dispose()


@pytest.fixture
def seeded_tenant(api_context: ApiTestContext) -> SeededTenant:
    session = api_context.session_factory()
    try:
        organization_one = Organization(name="Organization One")
        organization_two = Organization(name="Organization Two")
        session.add_all([organization_one, organization_two])
        session.flush()

        user_one = User(
            organization_id=organization_one.id,
            email="one@example.test",
            display_name="One",
        )
        user_two = User(
            organization_id=organization_two.id,
            email="two@example.test",
            display_name="Two",
        )
        session.add_all([user_one, user_two])
        session.flush()
        session.add_all([
            OrganizationMembership(user_id=user_one.id, organization_id=organization_one.id,
                                   status=MembershipStatus.ACTIVE),
            OrganizationMembership(user_id=user_two.id, organization_id=organization_two.id,
                                   status=MembershipStatus.ACTIVE),
        ])
        session.commit()

        return SeededTenant(
            organization_one_id=organization_one.id,
            organization_two_id=organization_two.id,
            user_one_id=user_one.id,
            user_two_id=user_two.id,
        )
    finally:
        session.close()


@pytest.fixture
def grant_permissions(api_context):
    """Explicit per-test grants; seeded_tenant itself remains unprivileged."""
    def grant(user_id, organization_id, *codes):
        with api_context.session_factory.begin() as session:
            membership = session.scalar(select(OrganizationMembership).where(
                OrganizationMembership.user_id == user_id,
                OrganizationMembership.organization_id == organization_id,
            ))
            assert membership is not None
            role = Role(organization_id=organization_id, key=str(uuid4()), name="Test grants")
            session.add(role)
            session.flush()
            for code in codes:
                permission = session.scalar(select(Permission).where(Permission.code == code))
                assert permission is not None
                session.add(RolePermission(role_id=role.id, permission_id=permission.id))
            assignment = MembershipRoleAssignment(organization_id=organization_id,
                                                 membership_id=membership.id, role_id=role.id)
            session.add(assignment)
            session.flush()
            return assignment.id
    return grant
