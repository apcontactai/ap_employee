"""Live PostgreSQL RLS tests.

Set TEST_DATABASE_URL to an empty disposable PostgreSQL database. The fixture
refuses the documented primary database name and refuses any non-empty target.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeoutError
from dataclasses import dataclass
from datetime import date, datetime, timezone
from decimal import Decimal
import os
from threading import Barrier, Event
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
from app.domain.enums import (
    DocumentSecurityStatus,
    DocumentSource,
    ExtractionFieldValueState,
    ExtractionInputIntegrityStatus,
    ExtractionRecordOrigin,
    ExtractionStatus,
    InvoiceStatus,
    MembershipStatus,
)
from app.domain.models import (
    AuditEvent,
    Document,
    DocumentLink,
    ExtractionField,
    Invoice,
    InvoiceExtraction,
    InvoiceLineVersion,
    InvoiceValidation,
    InvoiceVersion,
    Organization,
    OrganizationMembership,
    User,
    Vendor,
)
from app.domain.permissions import PermissionCode as P
import app.services.invoice as invoice_service
from app.services.derived_result_freshness import FreshnessState, validation_freshness
from app.services.derived_result_history import (
    current_vendor_name,
    lock_invoice_for_freshness_read,
)
from app.services.errors import ResourceNotFoundError, StaleInvoiceVersionError
from app.services.invoice import (
    create_invoice,
    get_invoice,
    list_invoices,
    promote_extraction_candidate,
    update_invoice_after_review,
    validate_and_persist_invoice,
)
from app.services.workflow import InvoiceWorkflowService
from app.services.vendor import create_vendor


TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL")
TEST_RUNTIME_DATABASE_URL = os.environ.get("TEST_RUNTIME_DATABASE_URL")
INGRESS_RLS_TABLES = {"email_intake_routes", "inbound_messages", "inbound_message_parts"}
PROTECTED_TABLES = {
    *INGRESS_RLS_TABLES,
    "document_reviews", "document_review_revisions", "document_promotions",
    "document_understanding_requests", "document_understanding_attempts", "document_understanding_state",
    "document_scan_requests", "document_security_assessments", "document_security_state",
    "intake_submissions", "intake_attachments", "intake_stored_objects", "document_content_identities",
    "controlled_outbox",
    "controlled_failure_observations", "controlled_failure_dispositions", "controlled_worker_reports",
    "controlled_step_executions",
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
    "background_jobs",
    "background_job_runs",
    "service_identities",
    "employee_capability_assignments",
    "work_plan_revisions",
    "organization_memberships",
    "legal_entities",
    "audit_events",
}
WORKER_DISCOVERY_RLS_TABLES = {"organization_memberships", "legal_entities", "audit_events"}
FAILURE_HISTORY_TABLES = {"controlled_failure_observations", "controlled_failure_dispositions", "controlled_worker_reports"}


def assert_ingress_policy_contract(connection):
    # Deliberate exact catalog expressions, inspected on PostgreSQL 17.11.
    # SELECT policies intentionally have no WITH CHECK; ALL policies have both.
    ceiling = (
        "((organization_id = ( SELECT service_identities.organization_id\n"
        "   FROM service_identities\n"
        "  WHERE (((service_identities.database_role_name)::text = SESSION_USER) AND ((service_identities.status)::text = 'ACTIVE'::text) AND ((service_identities.purpose)::text = ANY ((ARRAY['EMAIL_INTAKE'::character varying, 'MACHINE_INTAKE'::character varying])::text[]))))) AND ((NULLIF(current_setting('app.current_organization_id'::text, true), ''::text) IS NULL) OR ((organization_id)::text = current_setting('app.current_organization_id'::text, true))) AND (EXISTS ( SELECT 1\n"
        "   FROM service_identities\n"
        "  WHERE (((service_identities.database_role_name)::text = SESSION_USER) AND ((service_identities.purpose)::text = 'EMAIL_INTAKE'::text)))))"
    )
    expected = {
        ("ingress_migration", "PERMISSIVE", ("ap_employee_migration",), "ALL", "true", "true"),
        ("ingress_human", "PERMISSIVE", ("ap_employee_user",), "SELECT",
         "((organization_id)::text = current_setting('app.current_organization_id'::text, true))", None),
        ("ingress_owner", "PERMISSIVE", ("ap_employee_execution_owner",), "ALL", ceiling, ceiling),
        ("ingress_owner_ceiling", "RESTRICTIVE", ("ap_employee_execution_owner",), "ALL", ceiling, ceiling),
        ("ingress_worker", "PERMISSIVE", ("ap_employee_worker",), "SELECT", ceiling, None),
    }
    for table in INGRESS_RLS_TABLES:
        actual = {
            (r.policyname, r.permissive, tuple(r.roles), r.cmd, r.qual, r.with_check)
            for r in connection.execute(text(
                "SELECT policyname,permissive,roles,cmd,qual,with_check FROM pg_policies "
                "WHERE schemaname='public' AND tablename=:table"), {"table": table})
        }
        assert actual == expected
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
        assert policy_count == len(PROTECTED_TABLES - {"document_reviews", "document_review_revisions", "document_promotions", "document_understanding_requests", "document_understanding_attempts", "document_understanding_state", "service_identities", "controlled_step_executions", "controlled_outbox", "document_scan_requests", "document_security_assessments", "document_security_state"} - WORKER_DISCOVERY_RLS_TABLES - FAILURE_HISTORY_TABLES - INGRESS_RLS_TABLES)
        assert_ingress_policy_contract(connection)
        for table in ("document_reviews", "document_review_revisions", "document_promotions"):
            assert set(connection.scalars(text("SELECT policyname FROM pg_policies WHERE schemaname='public' AND tablename=:table"), {"table": table})) == {"review_tenant"}
        assert connection.scalar(text("SELECT count(*) FROM pg_policies WHERE tablename IN ('document_scan_requests','document_security_assessments','document_security_state')")) == 23
        for table in ('document_understanding_requests','document_understanding_attempts','document_understanding_state'):
            assert set(connection.scalars(text('SELECT policyname FROM pg_policies WHERE schemaname=\'public\' AND tablename=:table'),dict(table=table)))=={
                'understanding_migration','understanding_tenant','understanding_worker','understanding_worker_ceiling','understanding_owner','understanding_owner_ceiling'}
        assert set(connection.scalars(text("SELECT policyname FROM pg_policies WHERE schemaname='public' AND tablename='controlled_outbox'"))) == {
            "outbox_read", "outbox_worker_ceiling", "outbox_owner_authority", "outbox_owner_ceiling_authority", "outbox_migration_maintenance",
        }
        for table in FAILURE_HISTORY_TABLES:
            assert set(connection.scalars(text("SELECT policyname FROM pg_policies WHERE schemaname='public' AND tablename=:table"), {"table": table})) == {
                "failure_history_read", "failure_worker_ceiling", "failure_owner_authority", "failure_owner_ceiling_authority",
            }
        for table in WORKER_DISCOVERY_RLS_TABLES:
            policies = set(connection.scalars(text(
                "SELECT policyname FROM pg_policies WHERE schemaname='public' AND tablename=:table"
            ), {"table": table}))
            expected = {f"api_select_{table}", f"worker_select_{table}",
                        f"worker_tenant_{table}", f"migration_maintenance_{table}",
                        f"execution_owner_{table}", f"execution_owner_ceiling_{table}"}
            if table == "audit_events":
                expected |= {"api_insert_audit_events", "worker_insert_audit_events", "worker_audit_attribution", "ingress_owner_extension"}
            assert policies == expected
        service_identity_policies = set(connection.scalars(text(
            "SELECT policyname FROM pg_policies WHERE schemaname = 'public' "
            "AND tablename = 'service_identities'"
        )))
        assert service_identity_policies == {
            "migration_service_identity_maintenance",
            "worker_own_service_identity",
            "execution_owner_service_identities",
            "execution_owner_ceiling_service_identities",
        }
        history_policies = set(connection.scalars(text(
            "SELECT policyname FROM pg_policies WHERE schemaname='public' "
            "AND tablename='controlled_step_executions'"
        )))
        assert history_policies == {
            "execution_history_read", "execution_history_worker_ceiling",
            "execution_owner_controlled_step_executions",
            "execution_owner_ceiling_controlled_step_executions",
        }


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
        # Initial line snapshots must be assembled before their version commits.
        invoice = invoice_service._create_invoice_records(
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
            # Owner-only cleanup of disposable synthetic fixtures, after the
            # actual runtime immutability assertions have completed.
            db.execute(text("ALTER TABLE invoice_versions DISABLE TRIGGER USER"))
            db.execute(text("ALTER TABLE invoice_line_versions DISABLE TRIGGER USER"))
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
            db.execute(text("ALTER TABLE invoice_versions ENABLE TRIGGER USER"))
            db.execute(text("ALTER TABLE invoice_line_versions ENABLE TRIGGER USER"))


def _seed_pg_promotion(pg_session_factory, pg_tenants, *, suffix: str):
    with pg_session_factory() as db:
        establish_validated_tenant_context(db, pg_tenants.organization_a)
        invoice = create_invoice(
            db,
            organization_id=pg_tenants.organization_a,
            actor_user_id=pg_tenants.user_a,
            vendor_id=pg_tenants.vendor_a,
            invoice_number=f"PG-PROMOTION-{suffix}-V1",
            invoice_date=date(2026, 9, 25),
            currency="INR",
            subtotal=Decimal("100.00"),
            tax=Decimal("18.00"),
            total=Decimal("118.00"),
        )
        invoice_id = invoice.id
        invoice.status = InvoiceStatus.NEEDS_REVIEW
        document = Document(
            organization_id=pg_tenants.organization_a,
            original_filename=f"promotion-{suffix}.pdf",
            content_type="application/pdf",
            size_bytes=1,
            storage_reference=f"promotion/{uuid4()}",
            content_sha256="a" * 64,
            source=DocumentSource.MANUAL_UPLOAD,
            security_status=DocumentSecurityStatus.UNASSESSED,
            created_by_actor_type="HUMAN",
            created_by_user_id=pg_tenants.user_a,
        )
        db.add(document)
        db.flush()
        db.add(
            DocumentLink(
                organization_id=pg_tenants.organization_a,
                document_id=document.id,
                invoice_id=invoice_id,
                created_by_actor_type="HUMAN",
                created_by_user_id=pg_tenants.user_a,
            )
        )
        db.flush()
        now = datetime.now(timezone.utc)
        extraction = InvoiceExtraction(
            organization_id=pg_tenants.organization_a,
            invoice_id=invoice_id,
            document_id=document.id,
            status=ExtractionStatus.PROCESSING,
            provider="fake",
            model_name="fake-v1",
            record_origin=ExtractionRecordOrigin.LIVE_EXTRACTION,
            requested_by_actor_type="HUMAN",
            requested_by_user_id=pg_tenants.user_a,
            extractor_version="invoice-header-v1",
            input_integrity_status=ExtractionInputIntegrityStatus.NOT_RECORDED,
            started_at=now,
        )
        db.add(extraction)
        db.flush()
        values = {
            "vendor_name": "Observed vendor",
            "invoice_number": f"PG-PROMOTION-{suffix}-V2",
            "invoice_date": "2026-09-25",
            "currency": "INR",
            "subtotal": "200.00",
            "tax": "36.00",
            "total": "236.00",
        }
        for name, value in values.items():
            db.add(
                ExtractionField(
                    organization_id=pg_tenants.organization_a,
                    extraction_id=extraction.id,
                    field_name=name,
                    value_state=ExtractionFieldValueState.PRESENT,
                    normalized_value_json=value,
                )
            )
        db.flush()
        extraction.status = ExtractionStatus.COMPLETED
        extraction.input_integrity_status = ExtractionInputIntegrityStatus.HASH_VERIFIED
        extraction.validation_result_json = {"is_valid": True}
        extraction.completed_at = datetime.now(timezone.utc)
        db.commit()
        return invoice_id, extraction.id, document.id


def _runtime_promotion_factory(postgresql_engine):
    if TEST_RUNTIME_DATABASE_URL is None:
        pytest.skip("TEST_RUNTIME_DATABASE_URL is unavailable.")
    assert TEST_DATABASE_URL is not None
    migration_url = make_url(TEST_DATABASE_URL)
    runtime_url = make_url(TEST_RUNTIME_DATABASE_URL)
    assert runtime_url.get_backend_name() == "postgresql"
    assert runtime_url.database == migration_url.database
    assert runtime_url.host == migration_url.host
    assert runtime_url.port == migration_url.port
    assert runtime_url.username == "ap_employee_user"
    assert runtime_url.database not in {
        None, "ap_employee", "postgres", "template0", "template1",
    }
    with postgresql_engine.begin() as connection:
        connection.execute(
            text(
                "GRANT SELECT ON TABLE invoices, vendors, users, audit_events "
                "TO ap_employee_user"
            )
        )
        connection.execute(text("GRANT UPDATE ON TABLE invoices TO ap_employee_user"))
        connection.execute(text("GRANT INSERT ON TABLE audit_events TO ap_employee_user"))
    engine = create_engine(
        TEST_RUNTIME_DATABASE_URL,
        poolclass=QueuePool,
        pool_size=2,
        max_overflow=0,
        pool_pre_ping=True,
    )
    return engine, sessionmaker(
        bind=engine,
        expire_on_commit=False,
        class_=Session,
    )


def _cleanup_pg_promotion(
    pg_session_factory,
    pg_tenants,
    *,
    invoice_id: UUID,
    extraction_id: UUID,
    document_id: UUID,
) -> None:
    with pg_session_factory.begin() as db:
        establish_validated_tenant_context(db, pg_tenants.organization_a)
        db.execute(text("ALTER TABLE invoice_versions DISABLE TRIGGER USER"))
        db.execute(text("ALTER TABLE invoice_line_versions DISABLE TRIGGER USER"))
        db.execute(
            update(Invoice)
            .where(Invoice.id == invoice_id)
            .values(current_version_id=None, row_version=1)
        )
        version_ids = select(InvoiceVersion.id).where(
            InvoiceVersion.invoice_id == invoice_id
        )
        db.execute(
            delete(InvoiceLineVersion).where(
                InvoiceLineVersion.invoice_version_id.in_(version_ids)
            )
        )
        db.execute(delete(InvoiceVersion).where(InvoiceVersion.invoice_id == invoice_id))
        db.execute(text("ALTER TABLE invoice_versions ENABLE TRIGGER USER"))
        db.execute(text("ALTER TABLE invoice_line_versions ENABLE TRIGGER USER"))
        db.execute(text("ALTER TABLE extraction_fields DISABLE TRIGGER USER"))
        db.execute(text("ALTER TABLE invoice_extractions DISABLE TRIGGER USER"))
        db.execute(
            delete(ExtractionField).where(ExtractionField.extraction_id == extraction_id)
        )
        db.execute(
            delete(InvoiceExtraction).where(InvoiceExtraction.id == extraction_id)
        )
        db.execute(text("ALTER TABLE invoice_extractions ENABLE TRIGGER USER"))
        db.execute(text("ALTER TABLE extraction_fields ENABLE TRIGGER USER"))
        db.execute(
            delete(DocumentLink).where(
                DocumentLink.document_id == document_id,
                DocumentLink.invoice_id == invoice_id,
            )
        )
        db.execute(delete(Document).where(Document.id == document_id))
        db.execute(delete(AuditEvent).where(AuditEvent.entity_id == invoice_id))
        db.execute(delete(Invoice).where(Invoice.id == invoice_id))


def test_runtime_history_read_lock_and_vendor_lookup_respect_rls(
    postgresql_engine, pg_session_factory, pg_tenants,
):
    if TEST_RUNTIME_DATABASE_URL is None:
        pytest.skip("TEST_RUNTIME_DATABASE_URL is unavailable.")
    invoice_id, extraction_id, document_id = _seed_pg_promotion(
        pg_session_factory, pg_tenants, suffix=f"HISTORY-{uuid4()}"
    )
    runtime_engine, runtime_factory = _runtime_promotion_factory(postgresql_engine)
    try:
        with runtime_factory() as db:
            establish_validated_tenant_context(db, pg_tenants.organization_a)
            invoice = get_invoice(
                db, organization_id=pg_tenants.organization_a, invoice_id=invoice_id
            )
            locked = lock_invoice_for_freshness_read(db, invoice)
            assert locked.current_version_id == invoice.current_version_id
            assert current_vendor_name(db, locked)
        with runtime_factory() as db:
            establish_validated_tenant_context(db, pg_tenants.organization_b)
            with pytest.raises(ResourceNotFoundError):
                get_invoice(
                    db, organization_id=pg_tenants.organization_b,
                    invoice_id=invoice_id,
                )
    finally:
        runtime_engine.dispose()
        _cleanup_pg_promotion(
            pg_session_factory, pg_tenants,
            invoice_id=invoice_id, extraction_id=extraction_id,
            document_id=document_id,
        )


@pytest.mark.parametrize("authority_change", ["correction", "promotion"])
def test_validation_and_authority_change_serialize_on_invoice_row(
    pg_session_factory, pg_tenants, monkeypatch, authority_change,
):
    """A V1 validation cannot be reused to advance after V2 wins authority."""
    assert TEST_DATABASE_URL is not None
    invoice_id, extraction_id, document_id = _seed_pg_promotion(
        pg_session_factory, pg_tenants, suffix=f"VALIDATION-{authority_change}-{uuid4()}"
    )
    with pg_session_factory.begin() as db:
        establish_validated_tenant_context(db, pg_tenants.organization_a)
        invoice = db.get(Invoice, invoice_id)
        old_version_id = invoice.current_version_id
        invoice.status = InvoiceStatus.VALIDATION_REQUIRED

    concurrent_engine = create_engine(
        TEST_DATABASE_URL, poolclass=QueuePool, pool_size=2, max_overflow=0,
        pool_pre_ping=True,
    )
    concurrent_factory = sessionmaker(
        bind=concurrent_engine, expire_on_commit=False, class_=Session,
    )
    validating = Event()
    release_validation = Event()
    changing = Event()
    original_validate = invoice_service.validate_invoice

    def paused_validation(db, invoice, version):
        result = original_validate(db, invoice, version)
        validating.set()
        assert release_validation.wait(timeout=10)
        return result

    monkeypatch.setattr(invoice_service, "validate_invoice", paused_validation)

    def validate():
        with concurrent_factory() as db:
            establish_validated_tenant_context(db, pg_tenants.organization_a)
            row, _ = validate_and_persist_invoice(
                db,
                organization_id=pg_tenants.organization_a,
                actor_user_id=pg_tenants.user_a,
                invoice_id=invoice_id,
            )
            return row.id, row.source_invoice_version_id

    def change_authority():
        with concurrent_factory() as db:
            establish_validated_tenant_context(db, pg_tenants.organization_a)
            changing.set()
            if authority_change == "correction":
                update_invoice_after_review(
                    db,
                    organization_id=pg_tenants.organization_a,
                    actor_user_id=pg_tenants.user_a,
                    invoice_id=invoice_id,
                    vendor_id=pg_tenants.vendor_a,
                    invoice_number=f"PG-RACE-{uuid4()}",
                    invoice_date=date(2026, 9, 25),
                    currency="INR",
                    subtotal=Decimal("100.00"),
                    tax=Decimal("18.00"),
                    total=Decimal("118.00"),
                    reason="Concurrent correction after validation",
                    expected_row_version=1,
                )
            else:
                promote_extraction_candidate(
                    db,
                    organization_id=pg_tenants.organization_a,
                    actor_user_id=pg_tenants.user_a,
                    invoice_id=invoice_id,
                    extraction_id=extraction_id,
                    reason="Concurrent promotion after validation",
                    expected_row_version=1,
                )

    try:
        with ThreadPoolExecutor(max_workers=2) as executor:
            validation_future = executor.submit(validate)
            assert validating.wait(timeout=10)
            change_future = executor.submit(change_authority)
            assert changing.wait(timeout=10)
            with pytest.raises(FutureTimeoutError):
                change_future.result(timeout=0.2)
            release_validation.set()
            validation_id, source_id = validation_future.result(timeout=10)
            change_future.result(timeout=10)

        with pg_session_factory() as db:
            establish_validated_tenant_context(db, pg_tenants.organization_a)
            invoice = db.get(Invoice, invoice_id)
            historical = db.get(InvoiceValidation, validation_id)
            assert source_id == old_version_id
            assert invoice.current_version_id != old_version_id
            assert validation_freshness(
                historical, invoice.current_version_id
            ) == FreshnessState.STALE
            InvoiceWorkflowService(db).mark_ready_for_approval(
                organization_id=pg_tenants.organization_a,
                invoice_id=invoice_id,
                actor_user_id=pg_tenants.user_a,
            )
            newest = db.scalar(
                select(InvoiceValidation)
                .where(InvoiceValidation.invoice_id == invoice_id)
                .order_by(
                    InvoiceValidation.performed_at.desc(), InvoiceValidation.id.desc()
                )
            )
            assert newest.source_invoice_version_id == invoice.current_version_id
            assert newest.id != validation_id
    finally:
        release_validation.set()
        concurrent_engine.dispose()
        with pg_session_factory.begin() as db:
            establish_validated_tenant_context(db, pg_tenants.organization_a)
            validation_ids = select(InvoiceValidation.id).where(
                InvoiceValidation.invoice_id == invoice_id
            )
            db.execute(delete(AuditEvent).where(
                AuditEvent.entity_type == "invoice_validation",
                AuditEvent.entity_id.in_(validation_ids),
            ))
            db.execute(delete(InvoiceValidation).where(
                InvoiceValidation.invoice_id == invoice_id
            ))
        _cleanup_pg_promotion(
            pg_session_factory, pg_tenants,
            invoice_id=invoice_id,
            extraction_id=extraction_id,
            document_id=document_id,
        )


def test_concurrent_promotions_with_same_validator_serialize(
    postgresql_engine,
    pg_session_factory,
    pg_tenants,
):
    if TEST_RUNTIME_DATABASE_URL is None:
        pytest.skip("TEST_RUNTIME_DATABASE_URL is unavailable.")
    invoice_id, extraction_id, document_id = _seed_pg_promotion(
        pg_session_factory, pg_tenants, suffix="PROMOTE"
    )
    runtime_engine, runtime_factory = _runtime_promotion_factory(postgresql_engine)
    barrier = Barrier(2)

    def attempt(reason: str) -> str:
        with runtime_factory() as db:
            establish_validated_tenant_context(db, pg_tenants.organization_a)
            barrier.wait(timeout=10)
            try:
                promote_extraction_candidate(
                    db,
                    organization_id=pg_tenants.organization_a,
                    actor_user_id=pg_tenants.user_a,
                    invoice_id=invoice_id,
                    extraction_id=extraction_id,
                    reason=reason,
                    expected_row_version=1,
                )
                return "success"
            except StaleInvoiceVersionError:
                return "stale"

    try:
        with ThreadPoolExecutor(max_workers=2) as executor:
            results = list(executor.map(attempt, ("Accept A", "Accept B")))
        assert sorted(results) == ["stale", "success"]
        with runtime_factory() as db:
            establish_validated_tenant_context(db, pg_tenants.organization_a)
            invoice = db.get(Invoice, invoice_id)
            versions = list(
                db.scalars(
                    select(InvoiceVersion).where(InvoiceVersion.invoice_id == invoice_id)
                )
            )
            promoted = [version for version in versions if version.origin == "PROMOTION"]
            assert len(versions) == 2
            assert len(promoted) == 1
            assert promoted[0].source_extraction_id == extraction_id
            assert invoice.current_version_id == promoted[0].id
            assert invoice.row_version == 2
    finally:
        runtime_engine.dispose()
        _cleanup_pg_promotion(
            pg_session_factory,
            pg_tenants,
            invoice_id=invoice_id,
            extraction_id=extraction_id,
            document_id=document_id,
        )


def test_promotion_and_correction_share_one_serialized_authority_stream(
    postgresql_engine,
    pg_session_factory,
    pg_tenants,
):
    if TEST_RUNTIME_DATABASE_URL is None:
        pytest.skip("TEST_RUNTIME_DATABASE_URL is unavailable.")
    invoice_id, extraction_id, document_id = _seed_pg_promotion(
        pg_session_factory, pg_tenants, suffix="MIXED"
    )
    runtime_engine, runtime_factory = _runtime_promotion_factory(postgresql_engine)
    barrier = Barrier(2)

    def promote() -> str:
        with runtime_factory() as db:
            establish_validated_tenant_context(db, pg_tenants.organization_a)
            barrier.wait(timeout=10)
            try:
                promote_extraction_candidate(
                    db,
                    organization_id=pg_tenants.organization_a,
                    actor_user_id=pg_tenants.user_a,
                    invoice_id=invoice_id,
                    extraction_id=extraction_id,
                    reason="Concurrent promotion",
                    expected_row_version=1,
                )
                return "promotion"
            except StaleInvoiceVersionError:
                return "stale"

    def correct() -> str:
        with runtime_factory() as db:
            establish_validated_tenant_context(db, pg_tenants.organization_a)
            barrier.wait(timeout=10)
            try:
                update_invoice_after_review(
                    db,
                    organization_id=pg_tenants.organization_a,
                    actor_user_id=pg_tenants.user_a,
                    invoice_id=invoice_id,
                    vendor_id=pg_tenants.vendor_a,
                    invoice_number="PG-MIXED-CORRECTION",
                    invoice_date=date(2026, 9, 25),
                    currency="INR",
                    subtotal=Decimal("300.00"),
                    tax=Decimal("54.00"),
                    total=Decimal("354.00"),
                    reason="Concurrent correction",
                    expected_row_version=1,
                )
                return "correction"
            except StaleInvoiceVersionError:
                return "stale"

    try:
        with ThreadPoolExecutor(max_workers=2) as executor:
            promotion_future = executor.submit(promote)
            correction_future = executor.submit(correct)
            results = [promotion_future.result(), correction_future.result()]
        assert results.count("stale") == 1
        assert len(set(results) & {"promotion", "correction"}) == 1
        with runtime_factory() as db:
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
            assert versions[1].origin in {"PROMOTION", "HUMAN_CORRECTION"}
    finally:
        runtime_engine.dispose()
        _cleanup_pg_promotion(
            pg_session_factory,
            pg_tenants,
            invoice_id=invoice_id,
            extraction_id=extraction_id,
            document_id=document_id,
        )
