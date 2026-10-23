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
from sqlalchemy import create_engine, inspect, text

from app.core.config import get_settings
from app.db.base import Base
from app.domain.enums import MembershipStatus
from app.domain.models import Organization, OrganizationMembership, User


def load_migration(filename: str):
    path = Path(__file__).resolve().parents[1] / "alembic/versions" / filename
    spec = spec_from_file_location(filename, path)
    module = module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def test_migration_preserves_existing_identity_data_and_matches_orm():
    migration = load_migration("0012_legal_entity_authority.py")
    engine = create_engine("sqlite+pysqlite://")
    organization_id, user_id, membership_id = uuid4(), uuid4(), uuid4()
    with engine.begin() as connection:
        connection.execute(text("PRAGMA foreign_keys=ON"))
        Organization.__table__.create(connection)
        User.__table__.create(connection)
        OrganizationMembership.__table__.create(connection)
        connection.execute(
            Organization.__table__.insert().values(
                id=organization_id, name="Existing organization"
            )
        )
        connection.execute(
            User.__table__.insert().values(
                id=user_id,
                organization_id=organization_id,
                email="existing@example.test",
            )
        )
        connection.execute(
            OrganizationMembership.__table__.insert().values(
                id=membership_id,
                organization_id=organization_id,
                user_id=user_id,
                status=MembershipStatus.ACTIVE,
            )
        )
        preserved_tables = ["organizations", "users", "organization_memberships"]
        before = {
            table: connection.execute(text(f"SELECT * FROM {table}")).all()
            for table in preserved_tables
        }

        with Operations.context(MigrationContext.configure(connection)):
            migration.upgrade()
            assert all(
                connection.scalar(text(f"SELECT count(*) FROM {table}")) == 0
                for table in (
                    "legal_entities",
                    "registrations",
                    "membership_legal_entity_scopes",
                )
            )
            assert {
                table: connection.execute(text(f"SELECT * FROM {table}")).all()
                for table in preserved_tables
            } == before
            targets = {
                "legal_entities",
                "registrations",
                "membership_legal_entity_scopes",
            }
            context = MigrationContext.configure(
                connection,
                opts={
                    "compare_type": True,
                    "compare_server_default": True,
                    "include_object": lambda obj, name, kind, reflected, comparison: (
                        kind != "table" or name in targets
                    ),
                },
            )
            assert compare_metadata(context, Base.metadata) == []
            assert connection.execute(text("PRAGMA foreign_key_check")).all() == []
            migration.downgrade()

        assert {
            table: connection.execute(text(f"SELECT * FROM {table}")).all()
            for table in preserved_tables
        } == before
        for table in (
            "legal_entities",
            "registrations",
            "membership_legal_entity_scopes",
        ):
            assert table not in inspect(connection).get_table_names()
    engine.dispose()


def test_postgresql_offline_sql_has_composite_tenant_constraints(monkeypatch):
    script = ScriptDirectory.from_config(Config("alembic.ini"))
    assert script.get_heads() == ["0026_controlled_employee_failure_authority"]
    assert (
        script.get_revision("0012_legal_entity_authority").down_revision
        == "0011_oidc_login_transactions"
    )
    monkeypatch.setenv(
        "MIGRATION_DATABASE_URL", "postgresql+psycopg://localhost/never_connect"
    )
    get_settings.cache_clear()
    try:
        output = StringIO()
        config = Config("alembic.ini", output_buffer=output)
        command.upgrade(
            config,
            "0011_oidc_login_transactions:0012_legal_entity_authority",
            sql=True,
        )
        sql = output.getvalue()
        assert "CREATE TABLE legal_entities" in sql
        assert "CREATE TABLE registrations" in sql
        assert "CREATE TABLE membership_legal_entity_scopes" in sql
        assert (
            "FOREIGN KEY(legal_entity_id, organization_id) REFERENCES legal_entities (id, organization_id)"
            in sql
        )
        assert (
            "FOREIGN KEY(membership_id, organization_id) REFERENCES organization_memberships (id, organization_id)"
            in sql
        )
        assert "UNIQUE (id, organization_id)" in sql
        assert "INSERT INTO membership_legal_entity_scopes" not in sql
        assert "DROP TABLE" not in sql
        assert "DELETE FROM" not in sql
        assert "TRUNCATE" not in sql

        output.seek(0)
        output.truncate(0)
        command.downgrade(
            config,
            "0012_legal_entity_authority:0011_oidc_login_transactions",
            sql=True,
        )
        downgrade_sql = output.getvalue()
        order = [
            downgrade_sql.index(f"DROP TABLE {table}")
            for table in (
                "membership_legal_entity_scopes",
                "registrations",
                "legal_entities",
            )
        ]
        assert order == sorted(order)
        assert "DROP TABLE organizations" not in downgrade_sql
        assert "DROP TABLE organization_memberships" not in downgrade_sql
    finally:
        get_settings.cache_clear()
