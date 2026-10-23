"""Migration and PostgreSQL checks for candidate-promotion provenance."""

from __future__ import annotations

from datetime import date, datetime, timezone
from decimal import Decimal
from importlib.util import module_from_spec, spec_from_file_location
import os
from pathlib import Path
from uuid import UUID

from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
import pytest
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import make_url
from sqlalchemy.pool import NullPool

from app.core.config import get_settings
from app.db.base import Base


TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL")


def _load_migration():
    path = (
        Path(__file__).resolve().parents[1]
        / "alembic/versions/0017_m2_candidate_promotion_provenance.py"
    )
    spec = spec_from_file_location("m2_candidate_promotion_migration", path)
    module = module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def test_source_chain_has_candidate_promotion_head():
    script = ScriptDirectory.from_config(Config("alembic.ini"))
    assert script.get_heads() == ["0026_controlled_employee_failure_authority"]
    assert (
        script.get_revision("0017_m2_candidate_promotion_provenance").down_revision
        == "0016_m2_immutable_extraction_attempts"
    )


def test_orm_declares_exact_promotion_provenance_contract():
    versions = Base.metadata.tables["invoice_versions"]
    extractions = Base.metadata.tables["invoice_extractions"]
    assert versions.c.source_extraction_id.nullable
    assert "uq_invoice_versions_source_extraction_id" in {
        constraint.name for constraint in versions.constraints
    }
    assert "fk_invoice_versions_source_extraction_same_invoice" in {
        constraint.name for constraint in versions.foreign_key_constraints
    }
    source_fk = next(
        constraint
        for constraint in versions.foreign_key_constraints
        if constraint.name == "fk_invoice_versions_source_extraction_same_invoice"
    )
    assert [element.parent.name for element in source_fk.elements] == [
        "source_extraction_id",
        "invoice_id",
        "organization_id",
    ]
    assert [element.column.name for element in source_fk.elements] == [
        "id",
        "invoice_id",
        "organization_id",
    ]
    assert "ck_invoice_versions_promotion_provenance" in {
        constraint.name for constraint in versions.constraints
    }
    assert "uq_invoice_extractions_id_invoice_organization" in {
        constraint.name for constraint in extractions.constraints
    }


def test_upgrade_refuses_preexisting_unprovenanced_promotion(monkeypatch):
    migration = _load_migration()

    class Dialect:
        name = "postgresql"

    class Bind:
        dialect = Dialect()

        def scalars(self, statement):
            return ["00000000-0000-0000-0000-000000000001"]

        def execute(self, *args, **kwargs):
            return None

        def scalar(self, *args, **kwargs):
            return True

    class FakeOp:
        def __init__(self):
            self.bind = Bind()
            self.schema_calls = []

        def get_bind(self):
            return self.bind

        def __getattr__(self, name):
            def record(*args, **kwargs):
                self.schema_calls.append((name, args, kwargs))
            return record

    fake = FakeOp()
    monkeypatch.setattr(migration, "op", fake)
    with pytest.raises(RuntimeError, match="existing PROMOTION"):
        migration.upgrade()
    assert fake.schema_calls == []


def test_downgrade_refuses_to_discard_promotion_provenance(monkeypatch):
    migration = _load_migration()

    class Bind:
        def scalars(self, statement):
            return ["00000000-0000-0000-0000-000000000001"]

        def execute(self, *args, **kwargs):
            return None

        def scalar(self, *args, **kwargs):
            return True

    class FakeOp:
        def get_bind(self):
            return Bind()

    monkeypatch.setattr(migration, "op", FakeOp())
    with pytest.raises(RuntimeError, match="discard candidate-promotion provenance"):
        migration._assert_downgrade_safe()


@pytest.mark.skipif(
    not TEST_DATABASE_URL,
    reason="TEST_DATABASE_URL is not configured for disposable PostgreSQL validation.",
)
def test_real_postgresql_schema_constraints_rls_and_grants():
    assert TEST_DATABASE_URL is not None
    url = make_url(TEST_DATABASE_URL)
    assert url.get_backend_name() == "postgresql"
    assert url.database not in {None, "ap_employee", "postgres", "template0", "template1"}
    engine = create_engine(TEST_DATABASE_URL, poolclass=NullPool, pool_pre_ping=True)
    with engine.connect() as connection:
        assert inspect(connection).get_table_names(schema="public") == []

    prior = os.environ.get("MIGRATION_DATABASE_URL")
    os.environ["MIGRATION_DATABASE_URL"] = TEST_DATABASE_URL
    get_settings.cache_clear()
    config = Config("alembic.ini")
    try:
        command.upgrade(config, "head")
        with engine.connect() as connection:
            assert connection.scalar(text("SELECT version_num FROM alembic_version")) == (
                "0026_controlled_employee_failure_authority"
            )
            constraints = {
                row[0]
                for row in connection.execute(
                    text(
                        "SELECT conname FROM pg_constraint "
                        "WHERE conrelid IN ("
                        "'invoice_versions'::regclass,'invoice_extractions'::regclass)"
                    )
                )
            }
            assert {
                "uq_invoice_extractions_id_invoice_organization",
                "fk_invoice_versions_source_extraction_same_invoice",
                "uq_invoice_versions_source_extraction_id",
                "ck_invoice_versions_promotion_provenance",
            }.issubset(constraints)
            rls = connection.execute(
                text(
                    "SELECT relrowsecurity,relforcerowsecurity "
                    "FROM pg_class WHERE oid='invoice_versions'::regclass"
                )
            ).one()
            assert tuple(rls) == (True, True)
            privileges = connection.execute(
                text(
                    "SELECT has_table_privilege('ap_employee_user','invoice_versions','SELECT'),"
                    "has_table_privilege('ap_employee_user','invoice_versions','INSERT'),"
                    "has_table_privilege('ap_employee_user','invoice_versions','UPDATE'),"
                    "has_table_privilege('ap_employee_user','invoice_versions','DELETE')"
                )
            ).one()
            assert tuple(privileges) == (True, True, False, False)
    finally:
        try:
            command.downgrade(config, "base")
            with engine.begin() as connection:
                connection.execute(text("DROP TABLE IF EXISTS alembic_version"))
        finally:
            engine.dispose()
            if prior is None:
                os.environ.pop("MIGRATION_DATABASE_URL", None)
            else:
                os.environ["MIGRATION_DATABASE_URL"] = prior
            get_settings.cache_clear()


@pytest.mark.skipif(
    not TEST_DATABASE_URL,
    reason="TEST_DATABASE_URL is not configured for disposable PostgreSQL validation.",
)
def test_real_postgresql_populated_0016_upgrade_preserves_nonpromotion_data():
    """Upgrade ordinary tenant data without fabricating promotion provenance."""

    assert TEST_DATABASE_URL is not None
    url = make_url(TEST_DATABASE_URL)
    assert url.get_backend_name() == "postgresql"
    assert url.database not in {None, "ap_employee", "postgres", "template0", "template1"}
    engine = create_engine(TEST_DATABASE_URL, poolclass=NullPool, pool_pre_ping=True)
    with engine.connect() as connection:
        assert inspect(connection).get_table_names(schema="public") == []

    recorded_at = datetime(2026, 1, 2, 3, 4, 5, tzinfo=timezone.utc)
    tenants = (
        {
            "organization_id": UUID("00000000-0000-0000-0000-000000000101"),
            "vendor_id": UUID("00000000-0000-0000-0000-000000000102"),
            "invoice_id": UUID("00000000-0000-0000-0000-000000000103"),
            "version_id": UUID("00000000-0000-0000-0000-000000000104"),
            "organization_name": "0016 migration tenant one",
            "vendor_name": "0016 migration vendor one",
            "invoice_number": "PRE-0017-ONE",
            "invoice_date": date(2026, 1, 2),
            "currency": "INR",
            "subtotal": Decimal("100.00"),
            "tax": Decimal("18.00"),
            "total": Decimal("118.00"),
        },
        {
            "organization_id": UUID("00000000-0000-0000-0000-000000000201"),
            "vendor_id": UUID("00000000-0000-0000-0000-000000000202"),
            "invoice_id": UUID("00000000-0000-0000-0000-000000000203"),
            "version_id": UUID("00000000-0000-0000-0000-000000000204"),
            "organization_name": "0016 migration tenant two",
            "vendor_name": "0016 migration vendor two",
            "invoice_number": "PRE-0017-TWO",
            "invoice_date": date(2026, 2, 3),
            "currency": "USD",
            "subtotal": Decimal("200.00"),
            "tax": Decimal("36.00"),
            "total": Decimal("236.00"),
        },
    )
    set_tenant = text(
        "SELECT set_config('app.current_organization_id', :organization_id, true)"
    )
    clear_tenant = text("SELECT set_config('app.current_organization_id', '', true)")

    prior = os.environ.get("MIGRATION_DATABASE_URL")
    os.environ["MIGRATION_DATABASE_URL"] = TEST_DATABASE_URL
    get_settings.cache_clear()
    config = Config("alembic.ini")
    try:
        command.upgrade(config, "0016_m2_immutable_extraction_attempts")
        with engine.begin() as connection:
            assert connection.scalar(text("SELECT version_num FROM alembic_version")) == (
                "0016_m2_immutable_extraction_attempts"
            )
            for tenant in tenants:
                connection.execute(
                    text(
                        "INSERT INTO organizations "
                        "(id, name, created_at, updated_at) "
                        "VALUES (:organization_id, :organization_name, :recorded_at, :recorded_at)"
                    ),
                    {**tenant, "recorded_at": recorded_at},
                )

            try:
                for tenant in tenants:
                    connection.execute(
                        set_tenant,
                        {"organization_id": str(tenant["organization_id"])},
                    )
                    values = {**tenant, "recorded_at": recorded_at}
                    connection.execute(
                        text(
                            "INSERT INTO vendors "
                            "(id, organization_id, name, tax_identifier, created_at, updated_at) "
                            "VALUES (:vendor_id, :organization_id, :vendor_name, NULL, "
                            ":recorded_at, :recorded_at)"
                        ),
                        values,
                    )
                    connection.execute(
                        text(
                            "INSERT INTO invoices ("
                            "id, organization_id, legal_entity_id, current_version_id, "
                            "row_version, vendor_id, invoice_number, invoice_date, currency, "
                            "subtotal, tax, total, status, created_at, updated_at"
                            ") VALUES ("
                            ":invoice_id, :organization_id, NULL, NULL, 1, :vendor_id, "
                            ":invoice_number, :invoice_date, :currency, :subtotal, :tax, "
                            ":total, 'NEEDS_REVIEW', :recorded_at, :recorded_at"
                            ")"
                        ),
                        values,
                    )
                    connection.execute(
                        text(
                            "INSERT INTO invoice_versions ("
                            "id, organization_id, invoice_id, version_number, "
                            "supersedes_version_id, origin, vendor_id, invoice_number, "
                            "invoice_date, currency, subtotal, tax, total, "
                            "source_recorded_at, created_by_actor_type, created_by_user_id, reason"
                            ") VALUES ("
                            ":version_id, :organization_id, :invoice_id, 1, NULL, "
                            "'LEGACY_BACKFILL', :vendor_id, :invoice_number, :invoice_date, "
                            ":currency, :subtotal, :tax, :total, :recorded_at, 'SYSTEM', NULL, NULL"
                            ")"
                        ),
                        values,
                    )
                    connection.execute(
                        text(
                            "UPDATE invoices SET current_version_id=:version_id "
                            "WHERE id=:invoice_id AND organization_id=:organization_id"
                        ),
                        values,
                    )
            finally:
                connection.execute(clear_tenant)

        command.upgrade(config, "0017_m2_candidate_promotion_provenance")
        with engine.begin() as connection:
            assert connection.scalar(text("SELECT version_num FROM alembic_version")) == (
                "0017_m2_candidate_promotion_provenance"
            )
            try:
                for tenant in tenants:
                    connection.execute(
                        set_tenant,
                        {"organization_id": str(tenant["organization_id"])},
                    )
                    row = connection.execute(
                        text(
                            "SELECT i.current_version_id, i.row_version, i.invoice_number, "
                            "i.invoice_date, i.currency, i.subtotal, i.tax, i.total, "
                            "v.id AS version_id, v.version_number, v.origin, v.vendor_id, "
                            "v.invoice_number AS version_invoice_number, "
                            "v.invoice_date AS version_invoice_date, "
                            "v.currency AS version_currency, v.subtotal AS version_subtotal, "
                            "v.tax AS version_tax, v.total AS version_total, "
                            "v.source_recorded_at, v.source_extraction_id "
                            "FROM invoices i JOIN invoice_versions v "
                            "ON v.id=i.current_version_id "
                            "AND v.invoice_id=i.id AND v.organization_id=i.organization_id "
                            "WHERE i.id=:invoice_id AND i.organization_id=:organization_id"
                        ),
                        tenant,
                    ).mappings().one()
                    assert row["current_version_id"] == tenant["version_id"]
                    assert row["row_version"] == 1
                    assert row["invoice_number"] == tenant["invoice_number"]
                    assert row["invoice_date"] == tenant["invoice_date"]
                    assert row["currency"] == tenant["currency"]
                    assert row["subtotal"] == tenant["subtotal"]
                    assert row["tax"] == tenant["tax"]
                    assert row["total"] == tenant["total"]
                    assert row["version_id"] == tenant["version_id"]
                    assert row["version_number"] == 1
                    assert row["origin"] == "LEGACY_BACKFILL"
                    assert row["vendor_id"] == tenant["vendor_id"]
                    assert row["version_invoice_number"] == tenant["invoice_number"]
                    assert row["version_invoice_date"] == tenant["invoice_date"]
                    assert row["version_currency"] == tenant["currency"]
                    assert row["version_subtotal"] == tenant["subtotal"]
                    assert row["version_tax"] == tenant["tax"]
                    assert row["version_total"] == tenant["total"]
                    assert row["source_recorded_at"] == recorded_at
                    assert row["source_extraction_id"] is None
            finally:
                connection.execute(clear_tenant)
    finally:
        try:
            command.downgrade(config, "base")
            with engine.begin() as connection:
                connection.execute(text("DROP TABLE IF EXISTS alembic_version"))
        finally:
            engine.dispose()
            if prior is None:
                os.environ.pop("MIGRATION_DATABASE_URL", None)
            else:
                os.environ["MIGRATION_DATABASE_URL"] = prior
            get_settings.cache_clear()
