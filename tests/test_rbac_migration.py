from importlib.util import module_from_spec, spec_from_file_location
from io import StringIO
from pathlib import Path
from uuid import uuid4

from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.operations import Operations
from alembic.script import ScriptDirectory
from sqlalchemy import create_engine, inspect, select, text

from app.core.config import get_settings
from app.db.base import Base
from app.domain.models import (
    AuditEvent,
    Invoice,
    InvoiceVersion,
    LegalEntity,
    Organization,
    Employee,
    ServiceIdentity,
    User,
    Vendor,
)

# Independent historical snapshot: later permissions belong to later migrations.
EXPECTED_0009_PERMISSION_CODES = {
    "vendor.read", "vendor.create", "invoice.read", "invoice.create", "invoice.correct",
    "invoice.process", "invoice.review", "invoice.complete", "document.read",
    "document.upload", "approval.decide",
}

def load_migration(filename):
    spec = spec_from_file_location(filename, Path(__file__).resolve().parents[1] / "alembic/versions" / filename)
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_migration_seeds_only_catalog_preserves_records_and_matches_orm():
    migration = load_migration("0009_rbac_foundation.py")
    previous = load_migration("0008_identity_membership_foundation.py")
    engine = create_engine("sqlite+pysqlite://")
    organization, user, vendor, invoice = [uuid4() for _ in range(4)]
    with engine.begin() as connection:
        connection.execute(text("PRAGMA foreign_keys=ON"))
        # Invoice now has a nullable cyclic pointer to invoice_versions. SQLite
        # still resolves the referenced table when an invoice row is inserted,
        # so create the version table first even though this historical test
        # intentionally exercises only the 0008 -> 0009 migration range.
        for model in (
            Organization,
            User,
            Vendor,
            LegalEntity,
            InvoiceVersion,
            Invoice,
            Employee,
            ServiceIdentity,
            AuditEvent,
        ):
            model.__table__.create(connection)
        connection.execute(Organization.__table__.insert().values(id=organization, name="Migration organization"))
        connection.execute(User.__table__.insert().values(id=user, organization_id=organization, email="migration@example.test"))
        connection.execute(Vendor.__table__.insert().values(id=vendor, organization_id=organization, name="Existing vendor"))
        connection.execute(Invoice.__table__.insert().values(id=invoice, organization_id=organization,
                                                            vendor_id=vendor, invoice_number="Existing invoice"))
        connection.execute(AuditEvent.__table__.insert().values(organization_id=organization, actor_user_id=user,
            event_type="existing", entity_type="invoice", entity_id=invoice, metadata={"preserved": True}))
        with Operations.context(MigrationContext.configure(connection)):
            previous.upgrade()
            connection.execute(Base.metadata.tables["external_human_identities"].insert().values(
                user_id=user, issuer="existing-issuer", subject="existing-subject"))
            legacy_tables = ["organizations", "users", "vendors", "invoices", "audit_events",
                             "organization_memberships", "external_human_identities"]
            before = {name: connection.execute(text(f"SELECT * FROM {name}")).all() for name in legacy_tables}
            migration.upgrade()
            assert set(connection.scalars(text("SELECT code FROM permissions"))) == EXPECTED_0009_PERMISSION_CODES
            for name in ("roles", "role_permissions", "membership_role_assignments"):
                assert connection.scalar(text(f"SELECT count(*) FROM {name}")) == 0
            assert {name: connection.execute(text(f"SELECT * FROM {name}")).all() for name in legacy_tables} == before
            targets = {"permissions", "roles", "role_permissions", "membership_role_assignments", "organization_memberships"}
            context = MigrationContext.configure(connection, opts={
                "compare_type": True, "compare_server_default": True,
                "include_object": lambda obj, name, kind, reflected, comparison: kind != "table" or name in targets,
            })
            assert compare_metadata(context, Base.metadata) == []
            assert connection.execute(text("PRAGMA foreign_key_check")).all() == []
            migration.downgrade()
            assert {name: connection.execute(text(f"SELECT * FROM {name}")).all() for name in legacy_tables} == before
            assert "permissions" not in inspect(connection).get_table_names()
            unique_names = {c["name"] for c in inspect(connection).get_unique_constraints("organization_memberships")}
            assert "uq_memberships_id_organization" not in unique_names
    engine.dispose()


def test_postgresql_offline_rbac_sql_and_single_head(monkeypatch):
    script = ScriptDirectory.from_config(Config("alembic.ini"))
    assert script.get_heads() == ["0026_controlled_employee_failure_authority"]
    assert script.get_revision("0009_rbac_foundation").down_revision == "0008_identity_membership"
    monkeypatch.setenv(
        "MIGRATION_DATABASE_URL", "postgresql+psycopg://localhost/never_connect"
    )
    get_settings.cache_clear()
    try:
        output = StringIO()
        config = Config("alembic.ini", output_buffer=output)
        command.upgrade(config, "0008_identity_membership:0009_rbac_foundation", sql=True)
        sql = output.getvalue()
        assert sql.count("INSERT INTO permissions") == len(EXPECTED_0009_PERMISSION_CODES)
        for table in ("roles", "role_permissions", "membership_role_assignments"):
            assert f"INSERT INTO {table}" not in sql
        assert "FOREIGN KEY(membership_id, organization_id)" in sql
        assert "FOREIGN KEY(role_id, organization_id)" in sql
        assert "ADD CONSTRAINT uq_memberships_id_organization UNIQUE (id, organization_id)" in sql
        assert "DROP TABLE" not in sql and "DELETE FROM" not in sql and "TRUNCATE" not in sql
        output.seek(0)
        output.truncate(0)
        command.downgrade(config, "0009_rbac_foundation:0008_identity_membership", sql=True)
        sql = output.getvalue()
        order = [sql.index(f"DROP TABLE {table}") for table in (
            "membership_role_assignments", "role_permissions", "roles", "permissions")]
        assert order == sorted(order)
        assert "DROP TABLE users" not in sql and "DROP TABLE organization_memberships" not in sql
    finally:
        get_settings.cache_clear()
