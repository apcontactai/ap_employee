"""Live PostgreSQL RLS tests.

Set TEST_DATABASE_URL to an empty disposable PostgreSQL database. The fixture
refuses the documented primary database name and refuses any non-empty target.
"""

from __future__ import annotations

from dataclasses import dataclass
import os
from uuid import UUID, uuid4

from alembic import command
from alembic.config import Config
from fastapi import HTTPException
import pytest
from sqlalchemy import create_engine, inspect, select, text
from sqlalchemy.engine import Engine, make_url
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import QueuePool

from app.api.deps import get_tenant_context
from app.api.identity import HumanPrincipal
from app.audit.service import persist_material_authorization_denial
from app.core.config import get_settings
from app.db.session import establish_validated_tenant_context
from app.domain.enums import MembershipStatus
from app.domain.models import (
    AuditEvent,
    Invoice,
    Organization,
    OrganizationMembership,
    User,
    Vendor,
)
from app.domain.permissions import PermissionCode as P
from app.services.invoice import list_invoices
from app.services.vendor import create_vendor


TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL")
PROTECTED_TABLES = {
    "vendors",
    "invoices",
    "invoice_versions",
    "invoice_line_versions",
    "invoice_documents",
    "invoice_validations",
    "invoice_extractions",
    "invoice_reconciliations",
    "employees",
    "ap_work_items",
    "ap_tasks",
    "employee_actions",
    "ap_exceptions",
    "policies",
    "registrations",
}
pytestmark = pytest.mark.skipif(
    not TEST_DATABASE_URL,
    reason="TEST_DATABASE_URL is not configured for disposable PostgreSQL validation.",
)


@dataclass(frozen=True)
class PostgreSQLTenantData:
    organization_a: UUID
    organization_b: UUID
    user_a: UUID
    user_b: UUID
    vendor_a: UUID
    vendor_b: UUID


@pytest.fixture(scope="module")
def postgresql_engine() -> Engine:
    assert TEST_DATABASE_URL is not None
    url = make_url(TEST_DATABASE_URL)
    assert url.get_backend_name() == "postgresql"
    assert url.database not in {
        None,
        "ap_employee",
        "postgres",
        "template0",
        "template1",
    }, (
        "Refusing to use a primary/system PostgreSQL database for RLS tests."
    )

    engine = create_engine(
        TEST_DATABASE_URL,
        poolclass=QueuePool,
        pool_size=1,
        max_overflow=0,
        pool_pre_ping=True,
    )
    with engine.connect() as connection:
        existing = inspect(connection).get_table_names(schema="public")
        assert existing == [], (
            "TEST_DATABASE_URL must identify an empty disposable database; "
            f"found tables: {sorted(existing)}"
        )

    previous_migration_database_url = os.environ.get("MIGRATION_DATABASE_URL")
    os.environ["MIGRATION_DATABASE_URL"] = TEST_DATABASE_URL
    get_settings.cache_clear()
    config = Config("alembic.ini")
    try:
        command.upgrade(config, "head")
        yield engine
    finally:
        command.downgrade(config, "base")
        with engine.begin() as connection:
            connection.execute(text("DROP TABLE IF EXISTS alembic_version"))
        engine.dispose()
        if previous_migration_database_url is None:
            os.environ.pop("MIGRATION_DATABASE_URL", None)
        else:
            os.environ["MIGRATION_DATABASE_URL"] = previous_migration_database_url
        get_settings.cache_clear()


@pytest.fixture(scope="module")
def pg_session_factory(postgresql_engine):
    return sessionmaker(
        bind=postgresql_engine,
        expire_on_commit=False,
        class_=Session,
    )


@pytest.fixture(scope="module")
def pg_tenants(pg_session_factory) -> PostgreSQLTenantData:
    with pg_session_factory.begin() as db:
        organization_a = Organization(name=f"RLS A {uuid4()}")
        organization_b = Organization(name=f"RLS B {uuid4()}")
        db.add_all([organization_a, organization_b])
        db.flush()
        user_a = User(
            organization_id=organization_a.id,
            email=f"a-{uuid4()}@example.test",
        )
        user_b = User(
            organization_id=organization_b.id,
            email=f"b-{uuid4()}@example.test",
        )
        db.add_all([user_a, user_b])
        db.flush()
        db.add_all(
            [
                OrganizationMembership(
                    organization_id=organization_a.id,
                    user_id=user_a.id,
                    status=MembershipStatus.ACTIVE,
                ),
                OrganizationMembership(
                    organization_id=organization_b.id,
                    user_id=user_b.id,
                    status=MembershipStatus.ACTIVE,
                ),
            ]
        )

    with pg_session_factory() as db:
        establish_validated_tenant_context(db, organization_a.id)
        vendor_a = create_vendor(
            db,
            organization_id=organization_a.id,
            actor_user_id=user_a.id,
            name=f"Tenant A vendor {uuid4()}",
            tax_identifier=None,
        )

    with pg_session_factory() as db:
        establish_validated_tenant_context(db, organization_b.id)
        vendor_b = create_vendor(
            db,
            organization_id=organization_b.id,
            actor_user_id=user_b.id,
            name=f"Tenant B vendor {uuid4()}",
            tax_identifier=None,
        )

    return PostgreSQLTenantData(
        organization_a=organization_a.id,
        organization_b=organization_b.id,
        user_a=user_a.id,
        user_b=user_b.id,
        vendor_a=vendor_a.id,
        vendor_b=vendor_b.id,
    )


def test_live_role_is_not_superuser_or_bypassrls(postgresql_engine, pg_tenants):
    with postgresql_engine.connect() as connection:
        role = connection.execute(
            text(
                "SELECT r.rolsuper, r.rolbypassrls "
                "FROM pg_roles r WHERE r.rolname = current_user"
            )
        ).one()
        assert role == (False, False)

        protected = set(
            connection.scalars(
                text(
                    "SELECT c.relname FROM pg_class c "
                    "JOIN pg_namespace n ON n.oid = c.relnamespace "
                    "WHERE n.nspname = 'public' AND c.relrowsecurity "
                    "AND c.relforcerowsecurity"
                )
            )
        )
        assert protected == PROTECTED_TABLES
        policy_count = connection.scalar(
            text(
                "SELECT count(*) FROM pg_policies "
                "WHERE schemaname = 'public' AND policyname LIKE 'tenant_isolation_%' "
                "AND qual IS NOT NULL AND with_check IS NOT NULL"
            )
        )
        assert policy_count == len(PROTECTED_TABLES)


def test_bootstrap_tables_work_before_context_and_business_tables_fail_closed(
    pg_session_factory, pg_tenants,
):
    with pg_session_factory() as db:
        assert db.scalar(select(User.id).where(User.id == pg_tenants.user_a)) == (
            pg_tenants.user_a
        )
        assert db.scalar(
            select(OrganizationMembership.id).where(
                OrganizationMembership.user_id == pg_tenants.user_a
            )
        ) is not None
        assert db.scalar(select(Vendor.id)) is None
        assert list_invoices(
            db, organization_id=pg_tenants.organization_a, limit=100
        ) == []


def test_tenant_reads_own_rows_even_when_query_omits_or_misstates_filter(
    pg_session_factory, pg_tenants,
):
    with pg_session_factory() as db:
        establish_validated_tenant_context(db, pg_tenants.organization_a)
        assert set(db.scalars(select(Vendor.id))) == {pg_tenants.vendor_a}
        assert list(
            db.scalars(
                select(Vendor.id).where(
                    Vendor.organization_id == pg_tenants.organization_b
                )
            )
        ) == []


def test_cross_tenant_update_delete_insert_and_relationship_are_blocked(
    pg_session_factory, pg_tenants,
):
    with pg_session_factory.begin() as db:
        establish_validated_tenant_context(db, pg_tenants.organization_a)
        updated = db.execute(
            text("UPDATE vendors SET name = name || '-forged' WHERE id = :id"),
            {"id": pg_tenants.vendor_b},
        )
        deleted = db.execute(
            text("DELETE FROM vendors WHERE id = :id"),
            {"id": pg_tenants.vendor_b},
        )
        assert updated.rowcount == 0
        assert deleted.rowcount == 0

    with pg_session_factory() as db:
        establish_validated_tenant_context(db, pg_tenants.organization_a)
        db.add(
            Vendor(
                organization_id=pg_tenants.organization_b,
                name=f"Spoofed {uuid4()}",
            )
        )
        with pytest.raises(DBAPIError):
            db.flush()
        db.rollback()

    with pg_session_factory() as db:
        establish_validated_tenant_context(db, pg_tenants.organization_a)
        db.add(
            Invoice(
                organization_id=pg_tenants.organization_a,
                vendor_id=pg_tenants.vendor_b,
            )
        )
        with pytest.raises(IntegrityError):
            db.flush()
        db.rollback()


def test_sequential_pooled_tenants_and_missing_context_do_not_leak(
    pg_session_factory, pg_tenants,
):
    with pg_session_factory() as db:
        establish_validated_tenant_context(db, pg_tenants.organization_a)
        assert set(db.scalars(select(Vendor.id))) == {pg_tenants.vendor_a}
        db.commit()
        # A new transaction in the same validated request is safely rebound.
        assert set(db.scalars(select(Vendor.id))) == {pg_tenants.vendor_a}

    with pg_session_factory() as db:
        assert list(db.scalars(select(Vendor.id))) == []

    with pg_session_factory() as db:
        establish_validated_tenant_context(db, pg_tenants.organization_b)
        assert set(db.scalars(select(Vendor.id))) == {pg_tenants.vendor_b}

    with pg_session_factory() as db:
        assert list(db.scalars(select(Vendor.id))) == []


def test_rollback_error_path_does_not_leak_context(pg_session_factory, pg_tenants):
    with pg_session_factory() as db:
        establish_validated_tenant_context(db, pg_tenants.organization_a)
        existing_name = db.scalar(
            select(Vendor.name).where(Vendor.id == pg_tenants.vendor_a)
        )
        db.add(
            Vendor(
                organization_id=pg_tenants.organization_a,
                name=existing_name,
            )
        )
        with pytest.raises(IntegrityError):
            db.flush()
        db.rollback()

    with pg_session_factory() as db:
        assert list(db.scalars(select(Vendor.id))) == []


def test_only_server_validated_membership_establishes_live_context(
    pg_session_factory, pg_tenants,
):
    with pg_session_factory() as db:
        with pytest.raises(HTTPException) as denied:
            get_tenant_context(
                organization_id=pg_tenants.organization_b,
                x_organization_id=pg_tenants.organization_b,
                principal=HumanPrincipal(user_id=pg_tenants.user_a),
                db=db,
            )
        assert denied.value.status_code == 403
        assert list(db.scalars(select(Vendor.id))) == []

    with pg_session_factory() as db:
        tenant = get_tenant_context(
            organization_id=pg_tenants.organization_a,
            x_organization_id=pg_tenants.organization_a,
            principal=HumanPrincipal(user_id=pg_tenants.user_a),
            db=db,
        )
        assert tenant.organization_id == pg_tenants.organization_a
        assert set(db.scalars(select(Vendor.id))) == {pg_tenants.vendor_a}


def test_material_denial_rolls_back_business_transaction_before_audit_commit(
    pg_session_factory,
    pg_tenants,
):
    with pg_session_factory() as db:
        establish_validated_tenant_context(db, pg_tenants.organization_a)
        original_name = db.scalar(
            select(Vendor.name).where(Vendor.id == pg_tenants.vendor_a)
        )

    request_db = pg_session_factory()
    audit_db = pg_session_factory()
    try:
        establish_validated_tenant_context(request_db, pg_tenants.organization_a)
        vendor = request_db.get(Vendor, pg_tenants.vendor_a)
        vendor.name = f"uncommitted-{uuid4()}"
        request_db.flush()

        event = persist_material_authorization_denial(
            request_db=request_db,
            audit_db=audit_db,
            organization_id=pg_tenants.organization_a,
            actor_user_id=pg_tenants.user_a,
            action="vendor.create",
            required_permissions=[P.VENDOR_CREATE],
            reason="required_permission_not_granted",
            attempted_entity_type="vendor",
            attempted_entity_id=None,
        )
        event_id = event.id
    finally:
        request_db.close()
        audit_db.close()

    with pg_session_factory() as db:
        establish_validated_tenant_context(db, pg_tenants.organization_a)
        assert db.scalar(
            select(Vendor.name).where(Vendor.id == pg_tenants.vendor_a)
        ) == original_name
        denial_event = db.get(AuditEvent, event_id)
        assert denial_event is not None
        assert denial_event.organization_id == pg_tenants.organization_a
        assert denial_event.actor_user_id == pg_tenants.user_a
