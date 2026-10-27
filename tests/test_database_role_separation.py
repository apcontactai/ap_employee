from io import StringIO
from pathlib import Path

from alembic import command
from alembic.config import Config
from pydantic import ValidationError
import pytest

import app.core.config as config_module
from app.core.config import Settings


def settings(**overrides) -> Settings:
    values = {
        "_env_file": None,
        "app_environment": "testing",
        "database_url": "sqlite+pysqlite://",
        "migration_database_url": None,
    }
    values.update(overrides)
    return Settings(**values)


def test_runtime_configuration_does_not_require_migration_url():
    runtime_settings = settings()

    assert runtime_settings.database_url == "sqlite+pysqlite://"
    assert runtime_settings.migration_database_url is None

    session_source = (
        Path(__file__).resolve().parents[1] / "app/db/session.py"
    ).read_text(encoding="utf-8")
    assert "create_engine(settings.database_url" in session_source
    assert "migration_database_url" not in session_source


def test_migration_url_must_be_postgresql_when_configured():
    with pytest.raises(ValidationError, match="must use PostgreSQL"):
        settings(migration_database_url="sqlite+pysqlite://")


def test_alembic_fails_without_migration_url_and_never_falls_back(
    monkeypatch,
):
    runtime_only = settings(
        database_url="postgresql+psycopg://runtime.invalid/runtime_only"
    )
    monkeypatch.setattr(config_module, "get_settings", lambda: runtime_only)

    config = Config("alembic.ini", output_buffer=StringIO())
    with pytest.raises(RuntimeError, match="MIGRATION_DATABASE_URL is required") as error:
        command.upgrade(
            config,
            "0012_legal_entity_authority:0013_postgresql_tenant_rls",
            sql=True,
        )

    assert "runtime.invalid" not in str(error.value)
    assert "not used as a fallback" in str(error.value)


def test_alembic_uses_migration_url_instead_of_runtime_url(monkeypatch):
    separated = settings(
        database_url="sqlite+pysqlite://",
        migration_database_url="postgresql+psycopg://migration.invalid/never_connect",
    )
    monkeypatch.setattr(config_module, "get_settings", lambda: separated)

    output = StringIO()
    config = Config("alembic.ini", output_buffer=output)
    command.upgrade(
        config,
        "0012_legal_entity_authority:0013_postgresql_tenant_rls",
        sql=True,
    )

    sql = output.getvalue()
    assert 'ALTER TABLE "vendors" ENABLE ROW LEVEL SECURITY' in sql
    assert 'ALTER TABLE "vendors" FORCE ROW LEVEL SECURITY' in sql


def test_manual_role_template_preserves_least_privilege_boundary():
    template = (
        Path(__file__).resolve().parents[1]
        / "scripts/postgresql/m1_6_database_roles.sql"
    ).read_text(encoding="utf-8")

    assert "alembic_version" in template
    assert "invoice_versions" in template
    assert "invoice_line_versions" in template
    assert "documents" in template
    assert "document_links" in template
    assert "extraction_fields" in template
    assert "evidence_anchors" in template
    assert "OWNER TO ap_employee_migration" in template
    assert "REVOKE CREATE ON SCHEMA public FROM PUBLIC" in template
    assert "REVOKE ALL PRIVILEGES ON SCHEMA public FROM ap_employee_user" in template
    assert "NOBYPASSRLS" in template
    assert "pg_has_role('ap_employee_user', 'ap_employee_migration', 'MEMBER')" in template
    assert "REVOKE ALL ON TABLES FROM ap_employee_user" in template
    assert "REVOKE ALL ON SEQUENCES FROM ap_employee_user" in template
    assert "GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES" not in template
    assert "GRANT USAGE, SELECT ON SEQUENCES" not in template
    assert "NOINHERIT" not in template
    assert "ALTER ROLE ap_employee_user INHERIT" not in template
    assert "GRANT TRUNCATE" not in template
    assert "GRANT REFERENCES" not in template
    assert "GRANT TRIGGER" not in template
    assert "PASSWORD '" not in template
    update_section = template.split("GRANT UPDATE ON TABLE", 1)[1].split(
        "TO ap_employee_user", 1
    )[0]
    assert "invoice_versions" not in update_section
    assert "invoice_line_versions" not in update_section
    assert "documents" not in update_section
    assert "document_links" not in update_section
    assert "extraction_fields" not in update_section
    assert "evidence_anchors" not in update_section
