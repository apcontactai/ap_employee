"""Live PostgreSQL RLS tests.

Set TEST_DATABASE_URL to an empty disposable PostgreSQL database. The fixture
refuses the documented primary database name and refuses any non-empty target.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
import os
from threading import Barrier
from uuid import UUID, uuid4

from alembic import command
from alembic.config import Config
from fastapi import HTTPException
import pytest
from sqlalchemy import create_engine, delete, func, inspect, select, text, update
from sqlalchemy.engine import Engine, make_url
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import QueuePool

from app.api.deps import get_tenant_context
from app.api.identity import HumanPrincipal
from app.audit.service import persist_material_authorization_denial
from app.core.config import get_settings
from app.db.session import establish_validated_tenant_context
from app.domain.enums import InvoiceStatus, MembershipStatus
from app.domain.models import (
    AuditEvent,
    Invoice,
    InvoiceLineVersion,
    InvoiceVersion,
    Organization,
    OrganizationMembership,
    User,
    Vendor,
)
from app.domain.permissions import PermissionCode as P
from app.services.errors import StaleInvoiceVersionError
from app.services.invoice import (
    create_invoice,
    list_invoices,
    update_invoice_after_review,
)
from app.services.vendor import create_vendor


TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL")
TEST_RUNTIME_DATABASE_URL = os.environ.get("TEST_RUNTIME_DATABASE_URL")
PROTECTED_TABLES = {
    "vendors",
    "invoices",
    "invoice_versions",
    "invoice_line_versions",
    "documents",
    "document_links",
    "invoice_validations",
    "invoice_extractions",
    "extraction_fields",
    "evidence_anchors",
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


def test_concurrent_corrections_serialize_and_history_remains_append_only(
    postgresql_engine,
    pg_session_factory,
    pg_tenants,
):
    with pg_session_factory() as db:
        establish_validated_tenant_context(db, pg_tenants.organization_a)
        invoice = create_invoice(
            db,
            organization_id=pg_tenants.organization_a,
            actor_user_id=pg_tenants.user_a,
            vendor_id=pg_tenants.vendor_a,
            invoice_number="PG-CONCURRENT-001",
            invoice_date=date(2026, 9, 24),
            currency="INR",
            subtotal=Decimal("100.00"),
            tax=Decimal("18.00"),
            total=Decimal("118.00"),
        )
        invoice_id = invoice.id
        invoice.status = InvoiceStatus.NEEDS_REVIEW
        db.add(
            InvoiceLineVersion(
                organization_id=pg_tenants.organization_a,
                invoice_version_id=invoice.current_version_id,
                line_position=1,
                description="Concurrent correction line",
                quantity=Decimal("1.000000"),
                unit_price=Decimal("100.000000"),
                line_total=Decimal("118.00"),
            )
        )
        db.commit()

    assert TEST_DATABASE_URL is not None
    assert TEST_RUNTIME_DATABASE_URL is not None, (
        "A runtime-role URL for the same disposable target is required."
    )
    migration_url = make_url(TEST_DATABASE_URL)
    runtime_url = make_url(TEST_RUNTIME_DATABASE_URL)
    assert runtime_url.get_backend_name() == "postgresql"
    assert runtime_url.database == migration_url.database
    assert runtime_url.host == migration_url.host
    assert runtime_url.port == migration_url.port
    assert runtime_url.username == "ap_employee_user"
    assert runtime_url.database not in {
        None,
        "ap_employee",
        "postgres",
        "template0",
        "template1",
    }

    # The runtime role is cluster-wide, while the approved M1.6 grant script
    # was applied to the primary database only. Reproduce only the already
    # approved correction-path grants on this disposable database; 0014 itself
    # supplies SELECT/INSERT (and deliberately no UPDATE/DELETE) on history.
    with postgresql_engine.begin() as connection:
        connection.execute(
            text(
                "GRANT SELECT ON TABLE invoices, vendors, users, audit_events "
                "TO ap_employee_user"
            )
        )
        connection.execute(
            text("GRANT UPDATE ON TABLE invoices TO ap_employee_user")
        )
        connection.execute(
            text("GRANT INSERT ON TABLE audit_events TO ap_employee_user")
        )

    concurrent_engine = create_engine(
        TEST_RUNTIME_DATABASE_URL,
        poolclass=QueuePool,
        pool_size=2,
        max_overflow=0,
        pool_pre_ping=True,
    )
    concurrent_factory = sessionmaker(
        bind=concurrent_engine,
        expire_on_commit=False,
        class_=Session,
    )
    barrier = Barrier(2)

    def attempt_correction(suffix: str) -> str:
        with concurrent_factory() as db:
            establish_validated_tenant_context(db, pg_tenants.organization_a)
            barrier.wait(timeout=10)
            try:
                update_invoice_after_review(
                    db,
                    organization_id=pg_tenants.organization_a,
                    actor_user_id=pg_tenants.user_a,
                    invoice_id=invoice_id,
                    vendor_id=pg_tenants.vendor_a,
                    invoice_number=f"PG-CONCURRENT-{suffix}",
                    invoice_date=date(2026, 9, 24),
                    currency="INR",
                    subtotal=Decimal("100.00"),
                    tax=Decimal("18.00"),
                    total=Decimal("118.00"),
                    reason=f"Concurrent correction {suffix}",
                    expected_row_version=1,
                )
                return "success"
            except StaleInvoiceVersionError:
                return "stale"

    try:
        with ThreadPoolExecutor(max_workers=2) as executor:
            results = list(
                executor.map(attempt_correction, ("A", "B"))
            )
        assert sorted(results) == ["stale", "success"]

        with concurrent_factory() as db:
            establish_validated_tenant_context(db, pg_tenants.organization_a)
            invoice = db.get(Invoice, invoice_id)
            versions = list(
                db.scalars(
                    select(InvoiceVersion)
                    .where(InvoiceVersion.invoice_id == invoice_id)
                    .order_by(InvoiceVersion.version_number)
                )
            )
            assert len(versions) == 2
            assert invoice.row_version == 2
            assert invoice.current_version_id == versions[1].id
            assert versions[1].supersedes_version_id == versions[0].id
            assert db.scalar(
                select(func.count()).select_from(InvoiceLineVersion).where(
                    InvoiceLineVersion.invoice_version_id == versions[0].id
                )
            ) == 1
            assert db.scalar(
                select(func.count()).select_from(InvoiceLineVersion).where(
                    InvoiceLineVersion.invoice_version_id == versions[1].id
                )
            ) == 1

        with concurrent_factory() as db:
            establish_validated_tenant_context(db, pg_tenants.organization_b)
            assert list(
                db.scalars(
                    select(InvoiceVersion).where(
                        InvoiceVersion.invoice_id == invoice_id
                    )
                )
            ) == []

        with concurrent_factory() as db:
            establish_validated_tenant_context(db, pg_tenants.organization_a)
            with pytest.raises(DBAPIError):
                db.execute(
                    update(InvoiceVersion)
                    .where(InvoiceVersion.invoice_id == invoice_id)
                    .values(reason="forbidden history rewrite")
                )
                db.flush()
            db.rollback()
    finally:
        concurrent_engine.dispose()
        with pg_session_factory.begin() as db:
            establish_validated_tenant_context(db, pg_tenants.organization_a)
            db.execute(
                update(Invoice)
                .where(Invoice.id == invoice_id)
                .values(current_version_id=None, row_version=1)
            )
            db.execute(
                delete(InvoiceLineVersion).where(
                    InvoiceLineVersion.invoice_version_id.in_(
                        select(InvoiceVersion.id).where(
                            InvoiceVersion.invoice_id == invoice_id
                        )
                    )
                )
            )
            db.execute(
                delete(InvoiceVersion).where(
                    InvoiceVersion.invoice_id == invoice_id
                )
            )
            db.execute(
                delete(AuditEvent).where(
                    AuditEvent.entity_id == invoice_id
                )
            )
            db.execute(delete(Invoice).where(Invoice.id == invoice_id))
