"""Focused live PostgreSQL tests for the first additive M2 migration.

The module uses only TEST_DATABASE_URL and retains the existing empty,
disposable-database guard. It never substitutes the primary runtime URL.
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
from sqlalchemy.exc import IntegrityError
from sqlalchemy.pool import NullPool

from app.core.config import get_settings


TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(
    not TEST_DATABASE_URL,
    reason="TEST_DATABASE_URL is not configured for disposable PostgreSQL validation.",
)


@dataclass(frozen=True)
class LegacyData:
    organization_a: UUID
    organization_b: UUID
    invoice_a1: UUID
    invoice_a2: UUID
    invoice_b1: UUID
    vendor_a: UUID
    vendor_b: UUID


def load_migration():
    path = (
        Path(__file__).resolve().parents[1]
        / "alembic/versions/0014_m2_invoice_versions.py"
    )
    spec = spec_from_file_location("m2_invoice_version_migration", path)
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


def _seed_legacy_data(engine: Engine) -> LegacyData:
    organization_a, organization_b = uuid4(), uuid4()
    vendor_a, vendor_b = uuid4(), uuid4()
    invoice_a1, invoice_a2, invoice_b1 = uuid4(), uuid4(), uuid4()

    with engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO organizations (id, name) VALUES "
                "(:organization_a, :name_a), (:organization_b, :name_b)"
            ),
            {
                "organization_a": organization_a,
                "organization_b": organization_b,
                "name_a": f"M2 migration A {uuid4()}",
                "name_b": f"M2 migration B {uuid4()}",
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
                "name": f"M2 vendor A {uuid4()}",
            },
        )
        connection.execute(
            text(
                "INSERT INTO invoices ("
                "id, organization_id, vendor_id, invoice_number, invoice_date, "
                "currency, subtotal, tax, total, status"
                ") VALUES ("
                ":invoice_a1, :organization_id, :vendor_id, 'A-1', "
                "DATE '2026-01-10', 'INR', 100.25, 18.05, 118.30, 'RECEIVED'"
                "), ("
                ":invoice_a2, :organization_id, :vendor_id, NULL, NULL, "
                "NULL, NULL, NULL, NULL, 'NEEDS_REVIEW'"
                ")"
            ),
            {
                "invoice_a1": invoice_a1,
                "invoice_a2": invoice_a2,
                "organization_id": organization_a,
                "vendor_id": vendor_a,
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
                "name": f"M2 vendor B {uuid4()}",
            },
        )
        connection.execute(
            text(
                "INSERT INTO invoices ("
                "id, organization_id, vendor_id, invoice_number, invoice_date, "
                "currency, subtotal, tax, total, status"
                ") VALUES ("
                ":id, :organization_id, :vendor_id, 'B-1', "
                "DATE '2026-02-20', 'USD', 50.00, 0.00, 50.00, 'PROCESSING'"
                ")"
            ),
            {
                "id": invoice_b1,
                "organization_id": organization_b,
                "vendor_id": vendor_b,
            },
        )

    return LegacyData(
        organization_a=organization_a,
        organization_b=organization_b,
        invoice_a1=invoice_a1,
        invoice_a2=invoice_a2,
        invoice_b1=invoice_b1,
        vendor_a=vendor_a,
        vendor_b=vendor_b,
    )


@pytest.fixture(scope="module")
def migrated_database() -> tuple[Engine, LegacyData]:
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
        legacy = _seed_legacy_data(engine)
        command.upgrade(config, "0014_m2_invoice_versions")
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


def test_source_chain_has_one_new_head():
    script = ScriptDirectory.from_config(Config("alembic.ini"))
    assert script.get_heads() == ["0026_controlled_employee_failure_authority"]
    assert (
        script.get_revision("0014_m2_invoice_versions").down_revision
        == "0013_postgresql_tenant_rls"
    )


def test_backfill_preserves_exact_legacy_facts_and_creates_no_lines(
    migrated_database,
):
    engine, legacy = migrated_database
    expected_counts = {legacy.organization_a: 2, legacy.organization_b: 1}

    with engine.connect() as connection:
        for organization_id, expected_count in expected_counts.items():
            with connection.begin():
                _set_tenant(connection, organization_id)
                rows = connection.execute(
                    text(
                        "SELECT i.id, i.legal_entity_id, i.row_version, "
                        "i.current_version_id, v.id AS version_id, "
                        "v.version_number, v.origin, v.created_by_actor_type, "
                        "v.created_by_user_id, v.supersedes_version_id, v.reason, "
                        "v.source_recorded_at IS NOT DISTINCT FROM i.created_at "
                        "AS source_time_matches, "
                        "v.vendor_id IS NOT DISTINCT FROM i.vendor_id "
                        "AND v.invoice_number IS NOT DISTINCT FROM i.invoice_number "
                        "AND v.invoice_date IS NOT DISTINCT FROM i.invoice_date "
                        "AND v.currency IS NOT DISTINCT FROM i.currency "
                        "AND v.subtotal IS NOT DISTINCT FROM i.subtotal "
                        "AND v.tax IS NOT DISTINCT FROM i.tax "
                        "AND v.total IS NOT DISTINCT FROM i.total AS facts_match "
                        "FROM invoices i JOIN invoice_versions v "
                        "ON v.id=i.current_version_id "
                        "AND v.invoice_id=i.id "
                        "AND v.organization_id=i.organization_id "
                        "WHERE i.organization_id=:organization_id"
                    ),
                    {"organization_id": organization_id},
                ).mappings().all()
                assert len(rows) == expected_count
                assert all(row["legal_entity_id"] is None for row in rows)
                assert all(row["row_version"] == 1 for row in rows)
                assert all(row["current_version_id"] == row["version_id"] for row in rows)
                assert all(row["version_number"] == 1 for row in rows)
                assert all(row["origin"] == "LEGACY_BACKFILL" for row in rows)
                assert all(row["created_by_actor_type"] == "SYSTEM" for row in rows)
                assert all(row["created_by_user_id"] is None for row in rows)
                assert all(row["supersedes_version_id"] is None for row in rows)
                assert all(row["reason"] is None for row in rows)
                assert all(row["source_time_matches"] for row in rows)
                assert all(row["facts_match"] for row in rows)
                assert connection.scalar(
                    text(
                        "SELECT count(*) FROM invoice_line_versions "
                        "WHERE organization_id=:organization_id"
                    ),
                    {"organization_id": organization_id},
                ) == 0


def test_new_tables_are_owned_rls_protected_and_insert_only_for_runtime(
    migrated_database,
):
    engine, _ = migrated_database
    with engine.connect() as connection:
        rows = connection.execute(
            text(
                "SELECT c.relname, r.rolname, c.relrowsecurity, "
                "c.relforcerowsecurity "
                "FROM pg_class c "
                "JOIN pg_namespace n ON n.oid=c.relnamespace "
                "JOIN pg_roles r ON r.oid=c.relowner "
                "WHERE n.nspname='public' "
                "AND c.relname IN ('invoice_versions','invoice_line_versions') "
                "ORDER BY c.relname"
            )
        ).all()
        assert rows == [
            ("invoice_line_versions", "ap_employee_migration", True, True),
            ("invoice_versions", "ap_employee_migration", True, True),
        ]
        assert connection.scalar(
            text(
                "SELECT count(*) FROM pg_policies "
                "WHERE schemaname='public' "
                "AND tablename IN ('invoice_versions','invoice_line_versions') "
                "AND qual IS NOT NULL AND with_check IS NOT NULL"
            )
        ) == 2
        for table in ("invoice_versions", "invoice_line_versions"):
            assert connection.scalar(
                text("SELECT has_table_privilege('ap_employee_user', :table, 'SELECT')"),
                {"table": table},
            )
            assert connection.scalar(
                text("SELECT has_table_privilege('ap_employee_user', :table, 'INSERT')"),
                {"table": table},
            )
            assert not connection.scalar(
                text("SELECT has_table_privilege('ap_employee_user', :table, 'UPDATE')"),
                {"table": table},
            )
            assert not connection.scalar(
                text("SELECT has_table_privilege('ap_employee_user', :table, 'DELETE')"),
                {"table": table},
            )


def test_force_rls_and_composite_constraints_block_invalid_links(
    migrated_database,
):
    engine, legacy = migrated_database
    with engine.connect() as connection:
        assert connection.scalar(text("SELECT count(*) FROM invoice_versions")) == 0

    with engine.connect() as connection:
        transaction = connection.begin()
        try:
            _set_tenant(connection, legacy.organization_a)
            version_a2 = connection.scalar(
                text(
                    "SELECT current_version_id FROM invoices "
                    "WHERE id=:invoice_id"
                ),
                {"invoice_id": legacy.invoice_a2},
            )
            with pytest.raises(IntegrityError):
                connection.execute(
                    text(
                        "UPDATE invoices SET current_version_id=:version_id "
                        "WHERE id=:invoice_id"
                    ),
                    {"version_id": version_a2, "invoice_id": legacy.invoice_a1},
                )
        finally:
            transaction.rollback()

    with engine.connect() as connection:
        transaction = connection.begin()
        try:
            _set_tenant(connection, legacy.organization_a)
            with pytest.raises(IntegrityError):
                connection.execute(
                    text(
                        "INSERT INTO invoice_versions ("
                        "id, organization_id, invoice_id, version_number, origin, "
                        "vendor_id, created_by_actor_type"
                        ") VALUES ("
                        ":id, :organization_id, :invoice_id, 2, "
                        "'DIRECT_ENTRY', :vendor_id, 'HUMAN'"
                        ")"
                    ),
                    {
                        "id": uuid4(),
                        "organization_id": legacy.organization_a,
                        "invoice_id": legacy.invoice_a1,
                        "vendor_id": legacy.vendor_b,
                    },
                )
        finally:
            transaction.rollback()


def test_guarded_downgrade_refuses_authoritative_line_history(migrated_database):
    engine, legacy = migrated_database
    migration = load_migration()
    with engine.connect() as connection:
        transaction = connection.begin()
        try:
            _set_tenant(connection, legacy.organization_a)
            version_id = connection.scalar(
                text(
                    "SELECT current_version_id FROM invoices "
                    "WHERE id=:invoice_id"
                ),
                {"invoice_id": legacy.invoice_a1},
            )
            connection.execute(
                text(
                    "INSERT INTO invoice_line_versions ("
                    "id, organization_id, invoice_version_id, line_position, "
                    "description, quantity, unit_price, line_total"
                    ") VALUES ("
                    ":id, :organization_id, :version_id, 1, "
                    "'Preserved line', 1.000000, 100.250000, 100.25"
                    ")"
                ),
                {
                    "id": uuid4(),
                    "organization_id": legacy.organization_a,
                    "version_id": version_id,
                },
            )
            with Operations.context(MigrationContext.configure(connection)):
                with pytest.raises(RuntimeError, match="Refusing to downgrade"):
                    migration._assert_downgrade_safe()
        finally:
            transaction.rollback()
