"""Migration coverage for version-bound results and append-only reconciliation."""

from __future__ import annotations

from datetime import datetime, timezone
from importlib.util import module_from_spec, spec_from_file_location
import os
from pathlib import Path
from uuid import UUID, uuid4

from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
import pytest
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import IntegrityError
from sqlalchemy.pool import NullPool

from app.core.config import get_settings
from app.db.base import Base


TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL")
TEST_RUNTIME_DATABASE_URL = os.environ.get("TEST_RUNTIME_DATABASE_URL")
HEAD = "0018_m2_derived_result_provenance"
PREVIOUS = "0017_m2_candidate_promotion_provenance"


def _load_migration():
    path = (
        Path(__file__).resolve().parents[1]
        / "alembic/versions/0018_m2_derived_result_provenance.py"
    )
    spec = spec_from_file_location("m2_derived_result_migration", path)
    module = module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def _safe_url(value: str):
    url = make_url(value)
    assert url.get_backend_name() == "postgresql"
    assert url.database not in {
        None, "ap_employee", "postgres", "template0", "template1"
    }, "Refusing to use a primary/system PostgreSQL database."
    return url


def _set_tenant(connection, organization_id: UUID) -> None:
    connection.execute(
        text("SELECT set_config('app.current_organization_id', :id, true)"),
        {"id": str(organization_id)},
    )


def _clear_tenant(connection) -> None:
    connection.execute(text("SELECT set_config('app.current_organization_id', '', true)"))


def test_source_head_and_orm_contract():
    script = ScriptDirectory.from_config(Config("alembic.ini"))
    assert script.get_heads() == ["0026_controlled_employee_failure_authority"]
    assert script.get_revision(HEAD).down_revision == PREVIOUS
    for table_name in ("invoice_validations", "invoice_reconciliations"):
        table = Base.metadata.tables[table_name]
        assert table.c.source_invoice_version_id.nullable
        constraint = next(
            fk for fk in table.foreign_key_constraints
            if fk.name == f"fk_{table_name}_source_version_same_invoice"
        )
        assert [part.parent.name for part in constraint.elements] == [
            "source_invoice_version_id", "invoice_id", "organization_id"
        ]
        assert [part.column.name for part in constraint.elements] == [
            "id", "invoice_id", "organization_id"
        ]
    reconciliation = Base.metadata.tables["invoice_reconciliations"]
    assert "uq_invoice_reconciliations_org_invoice_extraction" not in {
        constraint.name for constraint in reconciliation.constraints
    }
    assert "ix_invoice_reconciliations_org_invoice_extraction_latest" in {
        index.name for index in reconciliation.indexes
    }
    extraction_fk = next(
        fk for fk in reconciliation.foreign_key_constraints
        if fk.name == "fk_invoice_reconciliations_extraction_same_invoice"
    )
    assert [part.parent.name for part in extraction_fk.elements] == [
        "extraction_id", "invoice_id", "organization_id"
    ]
    assert [part.column.name for part in extraction_fk.elements] == [
        "id", "invoice_id", "organization_id"
    ]


def test_preflight_refuses_invalid_existing_link_before_ddl(monkeypatch):
    migration = _load_migration()

    class Bind:
        dialect = type("Dialect", (), {"name": "postgresql"})()

        def scalars(self, statement):
            return [UUID("00000000-0000-0000-0000-000000000001")]

        def execute(self, *args, **kwargs):
            return None

        def scalar(self, *args, **kwargs):
            return True

    class FakeOp:
        def __init__(self):
            self.bind = Bind()
            self.ddl_calls = []

        def get_bind(self):
            return self.bind

        def __getattr__(self, name):
            def record(*args, **kwargs):
                self.ddl_calls.append(name)
            return record

    fake = FakeOp()
    monkeypatch.setattr(migration, "op", fake)
    with pytest.raises(RuntimeError, match="outside its invoice"):
        migration.upgrade()
    assert fake.ddl_calls == []


def _seed_pre_0016_data(engine):
    recorded_at = datetime(2026, 1, 2, 3, 4, 5, tzinfo=timezone.utc)
    tenants = (
        {
            "org": UUID("00000000-0000-0000-0000-000000001001"),
            "vendor": UUID("00000000-0000-0000-0000-000000001002"),
            "invoices": (
                (UUID("00000000-0000-0000-0000-000000001003"),
                 UUID("00000000-0000-0000-0000-000000001004")),
                (UUID("00000000-0000-0000-0000-000000001005"),
                 UUID("00000000-0000-0000-0000-000000001006")),
            ),
            "document": UUID("00000000-0000-0000-0000-000000001007"),
            "document_link": UUID("00000000-0000-0000-0000-000000001011"),
            "extraction": UUID("00000000-0000-0000-0000-000000001008"),
            "validation": UUID("00000000-0000-0000-0000-000000001009"),
            "reconciliation": UUID("00000000-0000-0000-0000-000000001010"),
        },
        {
            "org": UUID("00000000-0000-0000-0000-000000002001"),
            "vendor": UUID("00000000-0000-0000-0000-000000002002"),
            "invoices": (
                (UUID("00000000-0000-0000-0000-000000002003"),
                 UUID("00000000-0000-0000-0000-000000002004")),
            ),
            "document": UUID("00000000-0000-0000-0000-000000002007"),
            "document_link": UUID("00000000-0000-0000-0000-000000002011"),
            "extraction": UUID("00000000-0000-0000-0000-000000002008"),
            "validation": UUID("00000000-0000-0000-0000-000000002009"),
            "reconciliation": UUID("00000000-0000-0000-0000-000000002010"),
        },
    )
    with engine.begin() as connection:
        for tenant in tenants:
            connection.execute(
                text("INSERT INTO organizations (id, name) VALUES (:org, :name)"),
                {"org": tenant["org"], "name": f"0018 migration {tenant['org']}"},
            )
        try:
            for tenant in tenants:
                _set_tenant(connection, tenant["org"])
                connection.execute(
                    text("INSERT INTO vendors (id, organization_id, name) "
                         "VALUES (:vendor, :org, :name)"),
                    {"vendor": tenant["vendor"], "org": tenant["org"],
                     "name": f"Vendor {tenant['org']}"},
                )
                for position, (invoice_id, version_id) in enumerate(tenant["invoices"]):
                    values = {
                        "org": tenant["org"], "vendor": tenant["vendor"],
                        "invoice": invoice_id, "version": version_id,
                        "number": f"PRE-0018-{tenant['org']}-{position}",
                        "recorded_at": recorded_at,
                    }
                    connection.execute(
                        text("INSERT INTO invoices (id, organization_id, vendor_id, "
                             "invoice_number, status, current_version_id, row_version, "
                             "created_at, updated_at) VALUES (:invoice, :org, :vendor, "
                             ":number, 'NEEDS_REVIEW', NULL, 1, :recorded_at, :recorded_at)"),
                        values,
                    )
                    connection.execute(
                        text("INSERT INTO invoice_versions (id, organization_id, invoice_id, "
                             "version_number, origin, vendor_id, invoice_number, "
                             "source_recorded_at, created_by_actor_type) VALUES ("
                             ":version, :org, :invoice, 1, 'LEGACY_BACKFILL', :vendor, "
                             ":number, :recorded_at, 'SYSTEM')"),
                        values,
                    )
                    connection.execute(
                        text("UPDATE invoices SET current_version_id=:version "
                             "WHERE id=:invoice AND organization_id=:org"),
                        values,
                    )
                first_invoice = tenant["invoices"][0][0]
                values = {"org": tenant["org"], "invoice": first_invoice,
                          "document": tenant["document"],
                          "document_link": tenant["document_link"],
                          "extraction": tenant["extraction"],
                          "validation": tenant["validation"],
                          "reconciliation": tenant["reconciliation"],
                          "recorded_at": recorded_at}
                connection.execute(
                    text("INSERT INTO documents (id, organization_id, original_filename, "
                         "size_bytes, storage_reference, source, security_status, "
                         "created_at, updated_at) VALUES (:document, :org, 'legacy.pdf', "
                         "1, :storage, 'LEGACY_UNKNOWN', 'UNASSESSED', "
                         ":recorded_at, :recorded_at)"),
                    {**values, "storage": f"test/{tenant['document']}"},
                )
                connection.execute(
                    text("INSERT INTO document_links (id, organization_id, document_id, "
                         "invoice_id, created_at) VALUES (:document_link, :org, "
                         ":document, :invoice, :recorded_at)"),
                    values,
                )
                connection.execute(
                    text("INSERT INTO invoice_extractions (id, organization_id, invoice_id, "
                         "document_id, status) VALUES (:extraction, :org, "
                         ":invoice, :document, 'COMPLETED')"),
                    values,
                )
                connection.execute(
                    text("INSERT INTO invoice_validations (id, organization_id, "
                         "invoice_id, passed_checks, failed_checks, warnings, performed_at) "
                         "VALUES (:validation, :org, :invoice, '[]'::json, '[]'::json, "
                         "'[]'::json, :recorded_at)"),
                    values,
                )
                connection.execute(
                    text("INSERT INTO invoice_reconciliations (id, organization_id, "
                         "invoice_id, extraction_id, overall_status, results_json, "
                         "performed_at) VALUES (:reconciliation, :org, :invoice, "
                         ":extraction, 'incomplete', '{}'::json, :recorded_at)"),
                    values,
                )
        finally:
            _clear_tenant(connection)
    return tenants, recorded_at


def _cleanup_seeded_data(engine, tenants) -> None:
    with engine.begin() as connection:
        try:
            for tenant in tenants:
                _set_tenant(connection, tenant["org"])
                values = {"org": tenant["org"]}
                for table in (
                    "invoice_reconciliations", "invoice_validations",
                    "invoice_extractions", "document_links", "documents",
                ):
                    connection.execute(
                        text(f"DELETE FROM {table} WHERE organization_id=:org"), values
                    )
                connection.execute(
                    text("UPDATE invoices SET current_version_id=NULL "
                         "WHERE organization_id=:org"), values
                )
                for table in ("invoice_versions", "invoices", "vendors"):
                    connection.execute(
                        text(f"DELETE FROM {table} WHERE organization_id=:org"), values
                    )
        finally:
            _clear_tenant(connection)
        for tenant in tenants:
            connection.execute(
                text("DELETE FROM organizations WHERE id=:org"), {"org": tenant["org"]}
            )


@pytest.fixture(scope="module")
def populated_postgresql():
    if not TEST_DATABASE_URL:
        pytest.skip("TEST_DATABASE_URL is not configured for disposable PostgreSQL validation.")
    _safe_url(TEST_DATABASE_URL)
    engine = create_engine(TEST_DATABASE_URL, poolclass=NullPool, pool_pre_ping=True)
    with engine.connect() as connection:
        assert inspect(connection).get_table_names(schema="public") == [], (
            "TEST_DATABASE_URL must identify an empty disposable database."
        )
    prior = os.environ.get("MIGRATION_DATABASE_URL")
    os.environ["MIGRATION_DATABASE_URL"] = TEST_DATABASE_URL
    get_settings.cache_clear()
    config = Config("alembic.ini")
    tenants = None
    try:
        # The old extraction format must be seeded before 0016 installs its
        # immutable-attempt trigger. The relevant 0017 -> 0018 step still
        # starts with the populated, fully migrated 0017 schema.
        command.upgrade(config, "0015_m2_document_evidence")
        tenants, recorded_at = _seed_pre_0016_data(engine)
        command.upgrade(config, PREVIOUS)

        # M1.6 runtime-role privileges are established by the separate PostgreSQL
        # role bootstrap, not by the Alembic migration chain. Reproduce the
        # relevant historical 0017 state in this disposable migration fixture.
        with engine.begin() as connection:
            connection.execute(
                text(
                    "GRANT SELECT, INSERT ON TABLE "
                    "invoice_validations, invoice_reconciliations "
                    "TO ap_employee_user"
                )
            )
            connection.execute(
                text(
                    "REVOKE UPDATE, DELETE ON TABLE "
                    "invoice_validations, invoice_reconciliations "
                    "FROM ap_employee_user"
                )
            )

        with engine.connect() as connection:
            assert connection.scalar(
                text("SELECT version_num FROM alembic_version")
            ) == PREVIOUS

            privileges = connection.execute(
                text(
                    "SELECT "
                    "has_table_privilege('ap_employee_user', "
                    "'invoice_reconciliations', 'SELECT'), "
                    "has_table_privilege('ap_employee_user', "
                    "'invoice_reconciliations', 'INSERT'), "
                    "has_table_privilege('ap_employee_user', "
                    "'invoice_reconciliations', 'UPDATE'), "
                    "has_table_privilege('ap_employee_user', "
                    "'invoice_reconciliations', 'DELETE')"
                )
            ).one()

            assert tuple(privileges) == (True, True, False, False)

        # 0017 permits this same-tenant, wrong-invoice link. 0018 must reject
        # it before changing the schema, and PostgreSQL must roll back the DDL.
        first = tenants[0]
        invalid_id = uuid4()
        with engine.begin() as connection:
            _set_tenant(connection, first["org"])
            connection.execute(
                text("INSERT INTO invoice_reconciliations (id, organization_id, "
                     "invoice_id, extraction_id, overall_status, results_json) "
                     "VALUES (:id, :org, :invoice, :extraction, 'incomplete', '{}'::json)"),
                {"id": invalid_id, "org": first["org"],
                 "invoice": first["invoices"][1][0],
                 "extraction": first["extraction"]},
            )
        with pytest.raises(RuntimeError, match="outside its invoice"):
            command.upgrade(config, HEAD)
        with engine.begin() as connection:
            assert connection.scalar(text("SELECT version_num FROM alembic_version")) == PREVIOUS
            assert "source_invoice_version_id" not in {
                column["name"] for column in inspect(connection).get_columns(
                    "invoice_reconciliations"
                )
            }
            _set_tenant(connection, first["org"])
            connection.execute(
                text("DELETE FROM invoice_reconciliations WHERE id=:id"),
                {"id": invalid_id},
            )

        command.upgrade(config, HEAD)
        yield engine, config, tenants, recorded_at
    finally:
        try:
            if tenants is not None:
                _cleanup_seeded_data(engine, tenants)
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


def _assert_fk_rejects(engine, organization_id: UUID, statement: str, values) -> None:
    with engine.begin() as connection:
        _set_tenant(connection, organization_id)
        with pytest.raises(IntegrityError):
            with connection.begin_nested():
                connection.execute(text(statement), values)


def test_live_populated_upgrade_constraints_rls_grants_and_downgrade_guard(
    populated_postgresql,
):
    engine, config, tenants, recorded_at = populated_postgresql
    first, second = tenants
    with engine.begin() as connection:
        assert connection.scalar(text("SELECT version_num FROM alembic_version")) == HEAD
        for tenant in tenants:
            _set_tenant(connection, tenant["org"])
            row = connection.execute(
                text("SELECT v.id AS validation_id, v.source_invoice_version_id, "
                     "r.id AS reconciliation_id, r.source_invoice_version_id "
                     "AS reconciliation_source, r.extraction_id, r.performed_at, "
                     "r.overall_status, r.results_json FROM invoice_validations v "
                     "JOIN invoice_reconciliations r ON r.invoice_id=v.invoice_id "
                     "AND r.organization_id=v.organization_id "
                     "WHERE v.id=:validation AND r.id=:reconciliation"),
                {"validation": tenant["validation"],
                 "reconciliation": tenant["reconciliation"]},
            ).mappings().one()
            assert row["validation_id"] == tenant["validation"]
            assert row["reconciliation_id"] == tenant["reconciliation"]
            assert row["source_invoice_version_id"] is None
            assert row["reconciliation_source"] is None
            assert row["extraction_id"] == tenant["extraction"]
            assert row["performed_at"] == recorded_at
            assert row["overall_status"] == "incomplete"
            assert row["results_json"] == {}
            assert connection.scalar(
                text("SELECT count(*) FROM invoice_versions WHERE organization_id=:org"),
                {"org": tenant["org"]},
            ) == len(tenant["invoices"])
        _clear_tenant(connection)
        table_rows = connection.execute(
            text("SELECT c.relname, r.rolname, c.relrowsecurity, c.relforcerowsecurity "
                 "FROM pg_class c JOIN pg_roles r ON r.oid=c.relowner "
                 "WHERE c.relname IN ('invoice_validations','invoice_reconciliations') "
                 "ORDER BY c.relname")
        ).all()
        assert table_rows == [
            ("invoice_reconciliations", "ap_employee_migration", True, True),
            ("invoice_validations", "ap_employee_migration", True, True),
        ]
        privileges = connection.execute(
            text("SELECT "
                 "has_table_privilege('ap_employee_user','invoice_reconciliations','SELECT'), "
                 "has_table_privilege('ap_employee_user','invoice_reconciliations','INSERT'), "
                 "has_table_privilege('ap_employee_user','invoice_reconciliations','UPDATE'), "
                 "has_table_privilege('ap_employee_user','invoice_reconciliations','DELETE')")
        ).one()
        assert tuple(privileges) == (True, True, False, False)

    validation_update = (
        "UPDATE invoice_validations SET source_invoice_version_id=:source "
        "WHERE id=:row AND organization_id=:org"
    )
    reconciliation_update = (
        "UPDATE invoice_reconciliations SET source_invoice_version_id=:source "
        "WHERE id=:row AND organization_id=:org"
    )
    for statement, row_id in (
        (validation_update, first["validation"]),
        (reconciliation_update, first["reconciliation"]),
    ):
        for wrong_version in (
            first["invoices"][1][1], second["invoices"][0][1]
        ):
            _assert_fk_rejects(engine, first["org"], statement, {
                "row": row_id, "org": first["org"], "source": wrong_version,
            })
    _assert_fk_rejects(
        engine, first["org"],
        "UPDATE invoice_reconciliations SET invoice_id=:invoice "
        "WHERE id=:row AND organization_id=:org",
        {"invoice": first["invoices"][1][0], "row": first["reconciliation"],
         "org": first["org"]},
    )
    _assert_fk_rejects(
        engine, first["org"],
        "UPDATE invoice_reconciliations SET extraction_id=:extraction "
        "WHERE id=:row AND organization_id=:org",
        {"extraction": second["extraction"], "row": first["reconciliation"],
         "org": first["org"]},
    )

    bound_id = uuid4()
    duplicate_id = uuid4()
    with engine.begin() as connection:
        _set_tenant(connection, first["org"])
        connection.execute(
            text("INSERT INTO invoice_reconciliations (id, organization_id, invoice_id, "
                 "extraction_id, source_invoice_version_id, overall_status, results_json, "
                 "performed_at) VALUES (:id, :org, :invoice, :extraction, :source, "
                 "'match', '{}'::json, :performed_at)"),
            {"id": bound_id, "org": first["org"],
             "invoice": first["invoices"][0][0],
             "extraction": first["extraction"],
             "source": first["invoices"][0][1],
             "performed_at": recorded_at},
        )
        runs = connection.scalars(
            text("SELECT id FROM invoice_reconciliations "
                 "WHERE organization_id=:org AND invoice_id=:invoice "
                 "AND extraction_id=:extraction ORDER BY performed_at DESC, id DESC"),
            {"org": first["org"], "invoice": first["invoices"][0][0],
             "extraction": first["extraction"]},
        ).all()
        assert runs == sorted((first["reconciliation"], bound_id), reverse=True)
    with pytest.raises(RuntimeError, match="discard derived-result provenance"):
        command.downgrade(config, PREVIOUS)
    with engine.begin() as connection:
        assert connection.scalar(text("SELECT version_num FROM alembic_version")) == HEAD
        _set_tenant(connection, first["org"])
        connection.execute(text("DELETE FROM invoice_reconciliations WHERE id=:id"),
                           {"id": bound_id})
        connection.execute(
            text("INSERT INTO invoice_reconciliations (id, organization_id, invoice_id, "
                 "extraction_id, overall_status, results_json) VALUES "
                 "(:id, :org, :invoice, :extraction, 'match', '{}'::json)"),
            {"id": duplicate_id, "org": first["org"],
             "invoice": first["invoices"][0][0],
             "extraction": first["extraction"]},
        )
    with pytest.raises(RuntimeError, match="multiple reconciliation runs"):
        command.downgrade(config, PREVIOUS)
    with engine.begin() as connection:
        assert connection.scalar(text("SELECT version_num FROM alembic_version")) == HEAD
        _set_tenant(connection, first["org"])
        connection.execute(text("DELETE FROM invoice_reconciliations WHERE id=:id"),
                           {"id": duplicate_id})


@pytest.mark.skipif(
    not TEST_RUNTIME_DATABASE_URL,
    reason="TEST_RUNTIME_DATABASE_URL is not configured for restricted-role validation.",
)
def test_live_runtime_role_can_append_but_not_update(populated_postgresql):
    engine, _, tenants, _ = populated_postgresql
    assert TEST_RUNTIME_DATABASE_URL is not None
    assert TEST_DATABASE_URL is not None
    assert _safe_url(TEST_RUNTIME_DATABASE_URL).database == _safe_url(TEST_DATABASE_URL).database
    first = tenants[0]
    runtime_engine = create_engine(
        TEST_RUNTIME_DATABASE_URL, poolclass=NullPool, pool_pre_ping=True
    )
    try:
        with runtime_engine.connect() as connection:
            transaction = connection.begin()
            try:
                assert connection.scalar(text("SELECT current_user")) == "ap_employee_user"
                _set_tenant(connection, first["org"])
                new_id = uuid4()
                connection.execute(
                    text("INSERT INTO invoice_reconciliations (id, organization_id, "
                         "invoice_id, extraction_id, source_invoice_version_id, "
                         "overall_status, results_json) VALUES (:id, :org, :invoice, "
                         ":extraction, :source, 'match', '{}'::json)"),
                    {"id": new_id, "org": first["org"],
                     "invoice": first["invoices"][0][0],
                     "extraction": first["extraction"],
                     "source": first["invoices"][0][1]},
                )
                assert connection.scalar(
                    text("SELECT count(*) FROM invoice_reconciliations "
                         "WHERE organization_id=:org AND invoice_id=:invoice "
                         "AND extraction_id=:extraction"),
                    {"org": first["org"], "invoice": first["invoices"][0][0],
                     "extraction": first["extraction"]},
                ) == 2
                assert not connection.scalar(
                    text("SELECT has_table_privilege(current_user, "
                         "'invoice_reconciliations', 'UPDATE')")
                )
                assert connection.scalar(
                    text("SELECT source_invoice_version_id "
                         "FROM invoice_reconciliations WHERE id=:id"),
                    {"id": new_id},
                ) == first["invoices"][0][1]
            finally:
                transaction.rollback()
    finally:
        runtime_engine.dispose()
