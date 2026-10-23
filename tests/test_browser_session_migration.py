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
from app.domain.models import Organization, User


def load_migration(filename: str):
    path = Path(__file__).resolve().parents[1] / "alembic/versions" / filename
    spec = spec_from_file_location(filename, path)
    module = module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def test_browser_session_migration_is_narrow_preserves_users_and_matches_orm():
    migration = load_migration("0010_browser_sessions.py")
    engine = create_engine("sqlite+pysqlite://")
    organization_id, user_id = uuid4(), uuid4()
    with engine.begin() as connection:
        connection.execute(text("PRAGMA foreign_keys=ON"))
        Organization.__table__.create(connection)
        User.__table__.create(connection)
        connection.execute(Organization.__table__.insert().values(
            id=organization_id, name="Migration organization",
        ))
        connection.execute(User.__table__.insert().values(
            id=user_id, organization_id=organization_id, email="migration@example.test",
        ))
        before = connection.execute(text("SELECT * FROM users")).all()

        with Operations.context(MigrationContext.configure(connection)):
            migration.upgrade()
            assert connection.execute(text("SELECT * FROM users")).all() == before
            assert connection.scalar(text("SELECT count(*) FROM browser_sessions")) == 0
            context = MigrationContext.configure(connection, opts={
                "compare_type": True,
                "compare_server_default": True,
                "include_object": lambda obj, name, kind, reflected, comparison:
                    kind != "table" or name == "browser_sessions",
            })
            assert compare_metadata(context, Base.metadata) == []
            foreign_keys = inspect(connection).get_foreign_keys("browser_sessions")
            assert foreign_keys[0]["options"]["ondelete"] == "RESTRICT"
            migration.downgrade()

        assert "browser_sessions" not in inspect(connection).get_table_names()
        assert connection.execute(text("SELECT * FROM users")).all() == before
    engine.dispose()


def test_postgresql_offline_browser_session_sql_and_single_head(monkeypatch):
    script = ScriptDirectory.from_config(Config("alembic.ini"))
    assert script.get_heads() == ["0026_controlled_employee_failure_authority"]
    assert script.get_revision("0010_browser_sessions").down_revision == "0009_rbac_foundation"

    monkeypatch.setenv(
        "MIGRATION_DATABASE_URL", "postgresql+psycopg://localhost/never_connect"
    )
    get_settings.cache_clear()
    try:
        output = StringIO()
        config = Config("alembic.ini", output_buffer=output)
        command.upgrade(config, "0009_rbac_foundation:0010_browser_sessions", sql=True)
        sql = output.getvalue()
        assert "CREATE TABLE browser_sessions" in sql
        assert "FOREIGN KEY(user_id) REFERENCES users (id) ON DELETE RESTRICT" in sql
        assert "CREATE UNIQUE INDEX" in sql or "UNIQUE (token_digest)" in sql
        assert "DROP TABLE" not in sql
        assert "DELETE FROM" not in sql
        assert "TRUNCATE" not in sql

        output.seek(0)
        output.truncate(0)
        command.downgrade(config, "0010_browser_sessions:0009_rbac_foundation", sql=True)
        downgrade_sql = output.getvalue()
        assert "DROP TABLE browser_sessions" in downgrade_sql
        assert "DROP TABLE users" not in downgrade_sql
    finally:
        get_settings.cache_clear()
