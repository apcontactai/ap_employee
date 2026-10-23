from importlib.util import module_from_spec, spec_from_file_location
from io import StringIO
from pathlib import Path

from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.operations import Operations
from alembic.script import ScriptDirectory
from sqlalchemy import create_engine, inspect, text

from app.core.config import get_settings
from app.db.base import Base


def load_migration(filename: str):
    path = Path(__file__).resolve().parents[1] / "alembic/versions" / filename
    spec = spec_from_file_location(filename, path)
    module = module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def test_oidc_login_transaction_migration_is_narrow_and_matches_orm():
    migration = load_migration("0011_oidc_login_transactions.py")
    engine = create_engine("sqlite+pysqlite://")
    with engine.begin() as connection:
        with Operations.context(MigrationContext.configure(connection)):
            migration.upgrade()
            assert connection.scalar(
                text("SELECT count(*) FROM oidc_login_transactions")
            ) == 0
            context = MigrationContext.configure(connection, opts={
                "compare_type": True,
                "compare_server_default": True,
                "include_object": lambda obj, name, kind, reflected, comparison:
                    kind != "table" or name == "oidc_login_transactions",
            })
            assert compare_metadata(context, Base.metadata) == []
            migration.downgrade()
        assert "oidc_login_transactions" not in inspect(connection).get_table_names()
    engine.dispose()


def test_postgresql_offline_oidc_login_sql_and_single_head(monkeypatch):
    script = ScriptDirectory.from_config(Config("alembic.ini"))
    assert script.get_heads() == ["0026_controlled_employee_failure_authority"]
    assert (
        script.get_revision("0011_oidc_login_transactions").down_revision
        == "0010_browser_sessions"
    )
    monkeypatch.setenv(
        "MIGRATION_DATABASE_URL", "postgresql+psycopg://localhost/never_connect"
    )
    get_settings.cache_clear()
    try:
        output = StringIO()
        config = Config("alembic.ini", output_buffer=output)
        command.upgrade(
            config, "0010_browser_sessions:0011_oidc_login_transactions", sql=True
        )
        sql = output.getvalue()
        assert "CREATE TABLE oidc_login_transactions" in sql
        assert "UNIQUE (state_digest)" in sql
        assert "CREATE INDEX ix_oidc_login_transactions_expires_at" in sql
        assert "DROP TABLE" not in sql
        assert "DELETE FROM" not in sql
        assert "TRUNCATE" not in sql

        output.seek(0)
        output.truncate(0)
        command.downgrade(
            config, "0011_oidc_login_transactions:0010_browser_sessions", sql=True
        )
        downgrade_sql = output.getvalue()
        assert "DROP TABLE oidc_login_transactions" in downgrade_sql
        assert "DROP TABLE browser_sessions" not in downgrade_sql
        assert "DROP TABLE users" not in downgrade_sql
    finally:
        get_settings.cache_clear()
