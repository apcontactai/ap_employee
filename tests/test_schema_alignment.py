from io import StringIO
from uuid import uuid4

from alembic import command
from alembic.config import Config
from sqlalchemy import Enum, select, text

from app.audit.service import record_audit_event
from app.db.base import Base
from app.domain.models import AuditEvent, Employee


def test_employee_enum_lengths_are_stable():
    names = {"employees", "ap_work_items", "ap_tasks", "employee_actions",
             "ap_exceptions", "policies"}
    columns = [c for t in Base.metadata.tables.values() if t.name in names
               for c in t.columns if isinstance(c.type, Enum)]
    assert len(columns) == 11
    for column in columns:
        expected = 100 if column.table.name == "ap_work_items" and column.name == "status" else 50
        assert column.type.length == expected
        assert not column.type.native_enum
        assert not column.type.create_constraint
        assert all(len(value) <= expected for value in column.type.enums)


def test_employee_json_server_defaults():
    fields = {
        "employees": ["configuration"],
        "ap_tasks": ["input_data", "result_data"],
        "employee_actions": ["input_data", "output_data", "policy_evaluation", "permission_evaluation"],
        "ap_exceptions": ["evidence"],
        "policies": ["rules"],
    }
    for table, names in fields.items():
        for name in names:
            column = Base.metadata.tables[table].c[name]
            assert str(column.server_default.arg) == "'{}'"
            assert column.default is not None


def test_audit_runtime_uses_renamed_column(api_context, seeded_tenant):
    assert AuditEvent.event_metadata.property.columns[0].name == "metadata"
    assert "event_metadata" not in AuditEvent.__table__.c
    index = next(i for i in AuditEvent.__table__.indexes
                 if i.name == "ix_audit_events_organization_entity")
    assert [c.name for c in index.columns] == ["organization_id", "entity_type", "entity_id"]
    with api_context.session_factory() as session:
        event = record_audit_event(
            session, organization_id=seeded_tenant.organization_one_id,
            actor_user_id=seeded_tenant.user_one_id, event_type="test.alignment",
            entity_type="invoice", entity_id=uuid4(), metadata={"evidence": "retained"},
        )
        session.flush()
        assert session.scalar(select(AuditEvent.__table__.c.metadata).where(
            AuditEvent.id == event.id)) == {"evidence": "retained"}
        session.rollback()


def test_create_all_json_default_for_raw_insert(api_context, seeded_tenant):
    with api_context.session_factory() as session:
        # Raw SQL bypasses Python defaults and exercises the database default.
        session.execute(text(
            "INSERT INTO employees (id, organization_id, name, employee_type, status) "
            "VALUES (:id, :org, 'Default test', 'ACCOUNTS_PAYABLE', 'ACTIVE')"
        ), {"id": uuid4().hex, "org": seeded_tenant.organization_one_id.hex})
        assert session.scalar(select(Employee.configuration)) == {}
        session.rollback()


def test_forward_and_reverse_sql_only_rename(monkeypatch):
    monkeypatch.setenv(
        "MIGRATION_DATABASE_URL",
        "postgresql+psycopg://localhost/ap_employee_m04_clean",
    )
    from app.core.config import get_settings
    get_settings.cache_clear()
    try:
        output = StringIO()
        config = Config("alembic.ini", output_buffer=output)
        command.upgrade(config, "0006_employee_foundation:0007_orm_schema_alignment", sql=True)
        sql = output.getvalue()
        assert "RENAME event_metadata TO metadata" in sql
        assert "DROP TABLE" not in sql and "DELETE FROM" not in sql
        output.seek(0)
        output.truncate(0)
        command.downgrade(config, "0007_orm_schema_alignment:0006_employee_foundation", sql=True)
        sql = output.getvalue()
        assert "RENAME metadata TO event_metadata" in sql
        assert "DROP TABLE" not in sql and "DELETE FROM" not in sql
    finally:
        get_settings.cache_clear()
