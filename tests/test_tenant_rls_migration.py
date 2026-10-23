from importlib.util import module_from_spec, spec_from_file_location
from io import StringIO
from pathlib import Path

from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory

from app.core.config import get_settings


def load_migration():
    path = (
        Path(__file__).resolve().parents[1]
        / "alembic/versions/0013_postgresql_tenant_rls.py"
    )
    spec = spec_from_file_location("tenant_rls_migration", path)
    module = module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def test_postgresql_offline_rls_and_relational_hardening_sql(monkeypatch):
    migration = load_migration()
    script = ScriptDirectory.from_config(Config("alembic.ini"))
    assert script.get_heads() == ["0026_controlled_employee_failure_authority"]
    assert (
        script.get_revision("0013_postgresql_tenant_rls").down_revision
        == "0012_legal_entity_authority"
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
            "0012_legal_entity_authority:0013_postgresql_tenant_rls",
            sql=True,
        )
        sql = output.getvalue()

        for table in migration.PROTECTED_TABLES:
            assert f"CREATE POLICY \"tenant_isolation_{table}\"" in sql
            assert f"ALTER TABLE \"{table}\" ENABLE ROW LEVEL SECURITY" in sql
            assert f"ALTER TABLE \"{table}\" FORCE ROW LEVEL SECURITY" in sql
        assert sql.count("current_setting('app.current_organization_id', true)") == (
            len(migration.PROTECTED_TABLES) * 2
        )
        assert "WITH CHECK" in sql
        assert "FOREIGN KEY(vendor_id, organization_id)" in sql
        assert "REFERENCES vendors (id, organization_id)" in sql
        assert "FOREIGN KEY(document_id, organization_id)" in sql
        assert "FOREIGN KEY(task_id, organization_id)" in sql
        assert "INSERT INTO" not in sql
        assert all(
            f"UPDATE {table}" not in sql for table in migration.PROTECTED_TABLES
        )
        assert "DELETE FROM" not in sql
        assert "TRUNCATE" not in sql

        output.seek(0)
        output.truncate(0)
        command.downgrade(
            config,
            "0013_postgresql_tenant_rls:0012_legal_entity_authority",
            sql=True,
        )
        downgrade_sql = output.getvalue()
        for table in migration.PROTECTED_TABLES:
            assert f"DROP POLICY \"tenant_isolation_{table}\"" in downgrade_sql
            assert f"ALTER TABLE \"{table}\" DISABLE ROW LEVEL SECURITY" in downgrade_sql
        assert "FOREIGN KEY(vendor_id) REFERENCES vendors (id)" in downgrade_sql
        assert "DROP TABLE" not in downgrade_sql
        assert "DELETE FROM" not in downgrade_sql
        assert "TRUNCATE" not in downgrade_sql
    finally:
        get_settings.cache_clear()


def test_rls_scope_excludes_bootstrap_and_preauthority_tables():
    migration = load_migration()
    protected = set(migration.PROTECTED_TABLES)
    assert "registrations" in protected
    assert {
        "organizations",
        "users",
        "organization_memberships",
        "external_human_identities",
        "browser_sessions",
        "oidc_login_transactions",
        "permissions",
        "roles",
        "role_permissions",
        "membership_role_assignments",
        "legal_entities",
        "membership_legal_entity_scopes",
        "audit_events",
    }.isdisjoint(protected)
