"""Live PostgreSQL checks for the M2 document/evidence foundation.

Only TEST_DATABASE_URL is used. The fixture refuses primary/system databases
and any non-empty target before running migrations.
"""

from __future__ import annotations

from dataclasses import dataclass
from importlib.util import module_from_spec, spec_from_file_location
import os
from pathlib import Path
from uuid import UUID, uuid4

from alembic import command
from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.operations import Operations
from alembic.script import ScriptDirectory
import pytest
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import Engine, make_url
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.pool import NullPool

from app.core.config import get_settings


TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL")
TEST_RUNTIME_DATABASE_URL = os.environ.get("TEST_RUNTIME_DATABASE_URL")
pytestmark = pytest.mark.skipif(
    not TEST_DATABASE_URL,
    reason="TEST_DATABASE_URL is not configured for disposable PostgreSQL validation.",
)


@dataclass(frozen=True)
class LegacyEvidence:
    organization_a: UUID
    organization_b: UUID
    user_a: UUID
    invoice_a1: UUID
    invoice_a2: UUID
    invoice_b: UUID
    document_a: UUID
    extraction_a: UUID
    storage_reference: str


def _load_migration():
    path = (
        Path(__file__).resolve().parents[1]
        / "alembic/versions/0015_m2_document_evidence.py"
    )
    spec = spec_from_file_location("m2_document_evidence_migration", path)
    module = module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def _set_tenant(connection, organization_id: UUID) -> None:
    connection.execute(
        text(
            "SELECT set_config("
            "'app.current_organization_id', :organization_id, true)"
        ),
        {"organization_id": str(organization_id)},
    )


def _seed_legacy_evidence(engine: Engine) -> LegacyEvidence:
    organization_a, organization_b = uuid4(), uuid4()
    user_a = uuid4()
    vendor_a, vendor_b = uuid4(), uuid4()
    invoice_a1, invoice_a2, invoice_b = uuid4(), uuid4(), uuid4()
    document_a, extraction_a = uuid4(), uuid4()
    storage_reference = f"legacy/{uuid4()}"

    with engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO organizations (id, name) VALUES "
                "(:a, :name_a), (:b, :name_b)"
            ),
            {
                "a": organization_a,
                "b": organization_b,
                "name_a": f"Evidence A {uuid4()}",
                "name_b": f"Evidence B {uuid4()}",
            },
        )
        connection.execute(
            text(
                "INSERT INTO users (id, organization_id, email) "
                "VALUES (:id, :organization_id, :email)"
            ),
            {
                "id": user_a,
                "organization_id": organization_a,
                "email": f"evidence-{uuid4()}@example.test",
            },
        )

        _set_tenant(connection, organization_a)
        connection.execute(
            text(
                "INSERT INTO vendors (id, organization_id, name) "
                "VALUES (:id, :organization_id, :name)"
            ),
            {
                "id": vendor_a,
                "organization_id": organization_a,
                "name": f"Evidence vendor A {uuid4()}",
            },
        )
        connection.execute(
            text(
                "INSERT INTO invoices (id, organization_id, vendor_id, status) "
                "VALUES (:a1, :organization_id, :vendor_id, 'RECEIVED'), "
                "(:a2, :organization_id, :vendor_id, 'RECEIVED')"
            ),
            {
                "a1": invoice_a1,
                "a2": invoice_a2,
                "organization_id": organization_a,
                "vendor_id": vendor_a,
            },
        )
        connection.execute(
            text(
                "INSERT INTO invoice_documents ("
                "id, organization_id, invoice_id, original_filename, "
                "content_type, size_bytes, storage_reference"
                ") VALUES ("
                ":id, :organization_id, :invoice_id, 'legacy.pdf', "
                "'application/pdf', 17, :storage_reference)"
            ),
            {
                "id": document_a,
                "organization_id": organization_a,
                "invoice_id": invoice_a1,
                "storage_reference": storage_reference,
            },
        )
        connection.execute(
            text(
                "INSERT INTO invoice_extractions ("
                "id, organization_id, invoice_id, document_id, status"
                ") VALUES ("
                ":id, :organization_id, :invoice_id, :document_id, 'COMPLETED')"
            ),
            {
                "id": extraction_a,
                "organization_id": organization_a,
                "invoice_id": invoice_a1,
                "document_id": document_a,
            },
        )

        _set_tenant(connection, organization_b)
        connection.execute(
            text(
                "INSERT INTO vendors (id, organization_id, name) "
                "VALUES (:id, :organization_id, :name)"
            ),
            {
                "id": vendor_b,
                "organization_id": organization_b,
                "name": f"Evidence vendor B {uuid4()}",
            },
        )
        connection.execute(
            text(
                "INSERT INTO invoices (id, organization_id, vendor_id, status) "
                "VALUES (:id, :organization_id, :vendor_id, 'RECEIVED')"
            ),
            {
                "id": invoice_b,
                "organization_id": organization_b,
                "vendor_id": vendor_b,
            },
        )

    return LegacyEvidence(
        organization_a=organization_a,
        organization_b=organization_b,
        user_a=user_a,
        invoice_a1=invoice_a1,
        invoice_a2=invoice_a2,
        invoice_b=invoice_b,
        document_a=document_a,
        extraction_a=extraction_a,
        storage_reference=storage_reference,
    )


@pytest.fixture(scope="module")
def migrated_database() -> tuple[Engine, LegacyEvidence]:
    assert TEST_DATABASE_URL is not None
    url = make_url(TEST_DATABASE_URL)
    assert url.get_backend_name() == "postgresql"
    assert url.database not in {
        None,
        "ap_employee",
        "postgres",
        "template0",
        "template1",
    }, "Refusing to use a primary/system PostgreSQL database."

    engine = create_engine(TEST_DATABASE_URL, poolclass=NullPool, pool_pre_ping=True)
    with engine.connect() as connection:
        assert inspect(connection).get_table_names(schema="public") == [], (
            "TEST_DATABASE_URL must identify an empty disposable database."
        )

    previous_migration_url = os.environ.get("MIGRATION_DATABASE_URL")
    os.environ["MIGRATION_DATABASE_URL"] = TEST_DATABASE_URL
    get_settings.cache_clear()
    config = Config("alembic.ini")
    try:
        command.upgrade(config, "0013_postgresql_tenant_rls")
        legacy = _seed_legacy_evidence(engine)
        command.upgrade(config, "head")
        yield engine, legacy
    finally:
        command.downgrade(config, "base")
        with engine.begin() as connection:
            connection.execute(text("DROP TABLE IF EXISTS alembic_version"))
        engine.dispose()
        if previous_migration_url is None:
            os.environ.pop("MIGRATION_DATABASE_URL", None)
        else:
            os.environ["MIGRATION_DATABASE_URL"] = previous_migration_url
        get_settings.cache_clear()


def test_source_chain_has_document_evidence_head():
    script = ScriptDirectory.from_config(Config("alembic.ini"))
    assert script.get_heads() == ["0015_m2_document_evidence"]
    assert (
        script.get_revision("0015_m2_document_evidence").down_revision
        == "0014_m2_invoice_versions"
    )


def test_legacy_document_and_extraction_are_preserved_truthfully(migrated_database):
    engine, legacy = migrated_database
    with engine.connect() as connection:
        with connection.begin():
            _set_tenant(connection, legacy.organization_a)
            row = connection.execute(
                text(
                    "SELECT d.id, d.organization_id, d.original_filename, "
                    "d.content_type, d.size_bytes, d.storage_reference, "
                    "d.content_sha256, d.source, d.security_status, "
                    "d.created_by_actor_type, d.created_by_user_id, "
                    "l.invoice_id, l.created_by_actor_type AS link_actor, "
                    "l.created_by_user_id AS link_user, "
                    "l.created_at IS NOT DISTINCT FROM d.created_at AS time_matches "
                    "FROM documents d JOIN document_links l "
                    "ON l.document_id=d.id AND l.organization_id=d.organization_id "
                    "WHERE d.id=:document_id"
                ),
                {"document_id": legacy.document_a},
            ).mappings().one()
            assert row["organization_id"] == legacy.organization_a
            assert row["invoice_id"] == legacy.invoice_a1
            assert row["original_filename"] == "legacy.pdf"
            assert row["content_type"] == "application/pdf"
            assert row["size_bytes"] == 17
            assert row["storage_reference"] == legacy.storage_reference
            assert row["content_sha256"] is None
            assert row["source"] == "LEGACY_UNKNOWN"
            assert row["security_status"] == "UNASSESSED"
            assert row["created_by_actor_type"] is None
            assert row["created_by_user_id"] is None
            assert row["link_actor"] is None
            assert row["link_user"] is None
            assert row["time_matches"]
            assert connection.scalar(
                text(
                    "SELECT count(*) FROM invoice_extractions e "
                    "JOIN document_links l ON l.document_id=e.document_id "
                    "AND l.invoice_id=e.invoice_id "
                    "AND l.organization_id=e.organization_id "
                    "WHERE e.id=:extraction_id"
                ),
                {"extraction_id": legacy.extraction_a},
            ) == 1


def test_tables_are_owned_force_rls_protected_and_append_only(migrated_database):
    engine, _ = migrated_database
    with engine.connect() as connection:
        rows = connection.execute(
            text(
                "SELECT c.relname, r.rolname, c.relrowsecurity, "
                "c.relforcerowsecurity FROM pg_class c "
                "JOIN pg_namespace n ON n.oid=c.relnamespace "
                "JOIN pg_roles r ON r.oid=c.relowner "
                "WHERE n.nspname='public' "
                "AND c.relname IN ('documents','document_links') "
                "ORDER BY c.relname"
            )
        ).all()
        assert rows == [
            ("document_links", "ap_employee_migration", True, True),
            ("documents", "ap_employee_migration", True, True),
        ]
        assert connection.scalar(
            text(
                "SELECT count(*) FROM pg_policies WHERE schemaname='public' "
                "AND tablename IN ('documents','document_links') "
                "AND qual IS NOT NULL AND with_check IS NOT NULL"
            )
        ) == 2
        for table in ("documents", "document_links"):
            assert connection.scalar(
                text("SELECT has_table_privilege('ap_employee_user', :t, 'SELECT')"),
                {"t": table},
            )
            assert connection.scalar(
                text("SELECT has_table_privilege('ap_employee_user', :t, 'INSERT')"),
                {"t": table},
            )
            assert not connection.scalar(
                text("SELECT has_table_privilege('ap_employee_user', :t, 'UPDATE')"),
                {"t": table},
            )
            assert not connection.scalar(
                text("SELECT has_table_privilege('ap_employee_user', :t, 'DELETE')"),
                {"t": table},
            )


def test_force_rls_constraints_and_equal_hashes(migrated_database):
    engine, legacy = migrated_database
    with engine.connect() as connection:
        assert connection.scalar(text("SELECT count(*) FROM documents")) == 0

    digest = "a" * 64
    with engine.connect() as connection:
        transaction = connection.begin()
        try:
            _set_tenant(connection, legacy.organization_a)
            for suffix in ("one", "two"):
                connection.execute(
                    text(
                        "INSERT INTO documents ("
                        "id, organization_id, original_filename, size_bytes, "
                        "storage_reference, content_sha256, source, security_status, "
                        "created_by_actor_type, created_by_user_id"
                        ") VALUES ("
                        ":id, :organization_id, :filename, 1, :reference, :digest, "
                        "'MANUAL_UPLOAD', 'UNASSESSED', 'HUMAN', :user_id)"
                    ),
                    {
                        "id": uuid4(),
                        "organization_id": legacy.organization_a,
                        "filename": f"{suffix}.pdf",
                        "reference": f"new/{uuid4()}",
                        "digest": digest,
                        "user_id": legacy.user_a,
                    },
                )
            assert connection.scalar(
                text(
                    "SELECT count(*) FROM documents "
                    "WHERE organization_id=:organization_id "
                    "AND content_sha256=:digest"
                ),
                {"organization_id": legacy.organization_a, "digest": digest},
            ) == 2
        finally:
            transaction.rollback()

    with engine.connect() as connection:
        transaction = connection.begin()
        try:
            _set_tenant(connection, legacy.organization_a)
            with pytest.raises(IntegrityError):
                connection.execute(
                    text(
                        "INSERT INTO document_links ("
                        "id, organization_id, document_id, invoice_id"
                        ") VALUES (:id, :organization_id, :document_id, :invoice_id)"
                    ),
                    {
                        "id": uuid4(),
                        "organization_id": legacy.organization_a,
                        "document_id": legacy.document_a,
                        "invoice_id": legacy.invoice_b,
                    },
                )
        finally:
            transaction.rollback()


def test_runtime_actual_rls_and_immutable_grants(migrated_database):
    if TEST_RUNTIME_DATABASE_URL is None:
        pytest.skip("TEST_RUNTIME_DATABASE_URL is unavailable.")
    _migration_engine, legacy = migrated_database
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

    runtime_engine = create_engine(
        TEST_RUNTIME_DATABASE_URL,
        poolclass=NullPool,
        pool_pre_ping=True,
    )
    try:
        with runtime_engine.connect() as connection:
            assert connection.scalar(text("SELECT count(*) FROM documents")) == 0
        with runtime_engine.begin() as connection:
            _set_tenant(connection, legacy.organization_a)
            assert connection.scalar(text("SELECT count(*) FROM documents")) == 1

        for statement in (
            "UPDATE documents SET original_filename='forbidden.pdf'",
            "DELETE FROM document_links",
        ):
            with runtime_engine.connect() as connection:
                transaction = connection.begin()
                try:
                    _set_tenant(connection, legacy.organization_a)
                    with pytest.raises(DBAPIError):
                        connection.execute(text(statement))
                finally:
                    transaction.rollback()
    finally:
        runtime_engine.dispose()


def test_guarded_downgrade_refuses_new_evidence_history(migrated_database):
    engine, legacy = migrated_database
    migration = _load_migration()
    with engine.connect() as connection:
        transaction = connection.begin()
        try:
            _set_tenant(connection, legacy.organization_a)
            connection.execute(
                text(
                    "INSERT INTO document_links ("
                    "id, organization_id, document_id, invoice_id"
                    ") VALUES (:id, :organization_id, :document_id, :invoice_id)"
                ),
                {
                    "id": uuid4(),
                    "organization_id": legacy.organization_a,
                    "document_id": legacy.document_a,
                    "invoice_id": legacy.invoice_a2,
                },
            )
            with Operations.context(MigrationContext.configure(connection)):
                with pytest.raises(RuntimeError, match="Refusing to downgrade"):
                    migration._assert_downgrade_safe()
        finally:
            transaction.rollback()


def test_legacy_preflight_rejects_document_extraction_invoice_mismatch(
    migrated_database,
):
    engine, legacy = migrated_database
    migration = _load_migration()
    with engine.connect() as connection:
        transaction = connection.begin()
        try:
            _set_tenant(connection, legacy.organization_a)
            connection.execute(text("ALTER TABLE documents ADD COLUMN invoice_id uuid"))
            connection.execute(
                text(
                    "UPDATE documents d SET invoice_id=l.invoice_id "
                    "FROM document_links l "
                    "WHERE d.id=l.document_id "
                    "AND d.organization_id=l.organization_id"
                )
            )
            connection.execute(
                text(
                    "ALTER TABLE invoice_extractions DROP CONSTRAINT "
                    "fk_invoice_extractions_document_link"
                )
            )
            connection.execute(
                text(
                    "UPDATE invoice_extractions SET invoice_id=:invoice_id "
                    "WHERE id=:extraction_id"
                ),
                {
                    "invoice_id": legacy.invoice_a2,
                    "extraction_id": legacy.extraction_a,
                },
            )
            with Operations.context(MigrationContext.configure(connection)):
                with pytest.raises(RuntimeError, match="structurally inconsistent"):
                    migration._assert_legacy_integrity()
        finally:
            transaction.rollback()
