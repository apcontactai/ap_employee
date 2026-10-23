"""Disposable PostgreSQL checks for immutable extraction-attempt history."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from importlib.util import module_from_spec, spec_from_file_location
import json
import os
from pathlib import Path
from threading import Barrier, Event
from uuid import UUID, uuid4

from alembic import command
from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.operations import Operations
from alembic.script import ScriptDirectory
import pytest
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import Engine, make_url
from sqlalchemy.exc import DBAPIError
from sqlalchemy.pool import NullPool

from app.core.config import get_settings


TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL")
TEST_RUNTIME_DATABASE_URL = os.environ.get("TEST_RUNTIME_DATABASE_URL")
pytestmark = pytest.mark.skipif(
    not TEST_DATABASE_URL,
    reason="TEST_DATABASE_URL is not configured for disposable PostgreSQL validation.",
)


@dataclass(frozen=True)
class LegacyExtractionData:
    organization_a: UUID
    organization_b: UUID
    user_a: UUID
    invoice_a: UUID
    invoice_b: UUID
    document_a: UUID
    completed_ids: tuple[UUID, UUID]
    failed_ids: tuple[UUID, UUID, UUID]
    reconciliation_id: UUID


def _set_tenant(connection, organization_id: UUID) -> None:
    connection.execute(
        text(
            "SELECT set_config('app.current_organization_id', "
            ":organization_id, true)"
        ),
        {"organization_id": str(organization_id)},
    )


def _load_migration():
    path = (
        Path(__file__).resolve().parents[1]
        / "alembic/versions/0016_m2_immutable_extraction_attempts.py"
    )
    spec = spec_from_file_location("m2_extraction_candidate_migration", path)
    module = module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def _seed_legacy(engine: Engine) -> LegacyExtractionData:
    organization_a, organization_b = uuid4(), uuid4()
    user_a, user_b = uuid4(), uuid4()
    vendor_a, vendor_b = uuid4(), uuid4()
    invoice_a, invoice_b = uuid4(), uuid4()
    document_a, document_b = uuid4(), uuid4()
    completed_ids = (uuid4(), uuid4())
    failed_ids = (uuid4(), uuid4(), uuid4())
    reconciliation_id = uuid4()
    candidate = {
        "vendor_name": "Legacy candidate",
        "invoice_number": "LEGACY",
        "invoice_date": "2026-09-25",
        "currency": None,
        "subtotal": "100.00",
        "tax": "18.00",
        "total": "118.00",
    }
    metadata = {
        "provider": "gemini",
        "model": "gemini-3.8-flash",
        "usage": {"total_token_count": 100},
        "validation": {
            "is_valid": False,
            "passed_checks": [],
            "failed_checks": [{"code": "currency_present"}],
            "warnings": [],
        },
    }
    with engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO organizations (id,name) VALUES "
                "(:a,:aname),(:b,:bname)"
            ),
            {
                "a": organization_a,
                "b": organization_b,
                "aname": f"Extraction A {uuid4()}",
                "bname": f"Extraction B {uuid4()}",
            },
        )
        connection.execute(
            text(
                "INSERT INTO users (id,organization_id,email) VALUES "
                "(:ua,:a,:emaila),(:ub,:b,:emailb)"
            ),
            {
                "ua": user_a,
                "ub": user_b,
                "a": organization_a,
                "b": organization_b,
                "emaila": f"a-{uuid4()}@example.test",
                "emailb": f"b-{uuid4()}@example.test",
            },
        )
        for organization_id, vendor_id, invoice_id, document_id in (
            (organization_a, vendor_a, invoice_a, document_a),
            (organization_b, vendor_b, invoice_b, document_b),
        ):
            _set_tenant(connection, organization_id)
            connection.execute(
                text(
                    "INSERT INTO vendors (id,organization_id,name) "
                    "VALUES (:id,:organization_id,:name)"
                ),
                {
                    "id": vendor_id,
                    "organization_id": organization_id,
                    "name": f"Vendor {uuid4()}",
                },
            )
            connection.execute(
                text(
                    "INSERT INTO invoices (id,organization_id,vendor_id,status) "
                    "VALUES (:id,:organization_id,:vendor_id,'PROCESSING')"
                ),
                {
                    "id": invoice_id,
                    "organization_id": organization_id,
                    "vendor_id": vendor_id,
                },
            )
            connection.execute(
                text(
                    "INSERT INTO documents (id,organization_id,original_filename,"
                    "size_bytes,storage_reference,source,security_status) VALUES "
                    "(:id,:organization_id,'legacy.pdf',1,:reference,"
                    "'LEGACY_UNKNOWN','UNASSESSED')"
                ),
                {
                    "id": document_id,
                    "organization_id": organization_id,
                    "reference": f"legacy/{uuid4()}",
                },
            )
            connection.execute(
                text(
                    "INSERT INTO document_links (id,organization_id,document_id,"
                    "invoice_id) VALUES (:id,:organization_id,:document_id,:invoice_id)"
                ),
                {
                    "id": uuid4(),
                    "organization_id": organization_id,
                    "document_id": document_id,
                    "invoice_id": invoice_id,
                },
            )

        _set_tenant(connection, organization_a)
        for index, extraction_id in enumerate(completed_ids, start=1):
            connection.execute(
                text(
                    "INSERT INTO invoice_extractions (id,organization_id,invoice_id,"
                    "document_id,status,provider,model_name,extracted_data,metadata_json,"
                    "started_at,completed_at,created_at,updated_at) VALUES "
                    "(:id,:organization_id,:invoice_id,:document_id,'COMPLETED','gemini',"
                    "'gemini-3.8-flash',CAST(:candidate AS json),CAST(:metadata AS json),"
                    ":started,:completed,:started,:completed)"
                ),
                {
                    "id": extraction_id,
                    "organization_id": organization_a,
                    "invoice_id": invoice_a,
                    "document_id": document_a,
                    "candidate": json.dumps(candidate),
                    "metadata": json.dumps(metadata),
                    "started": f"2026-09-25 00:0{index}:00+00",
                    "completed": f"2026-09-25 00:0{index}:01+00",
                },
            )
        for index, extraction_id in enumerate(failed_ids, start=3):
            connection.execute(
                text(
                    "INSERT INTO invoice_extractions (id,organization_id,invoice_id,"
                    "document_id,status,provider,error_message,started_at,completed_at,"
                    "created_at,updated_at) VALUES "
                    "(:id,:organization_id,:invoice_id,:document_id,'FAILED','gemini',"
                    ":error,:started,:completed,:started,:completed)"
                ),
                {
                    "id": extraction_id,
                    "organization_id": organization_a,
                    "invoice_id": invoice_a,
                    "document_id": document_a,
                    "error": f"legacy failure {index}",
                    "started": f"2026-09-25 00:0{index}:00+00",
                    "completed": f"2026-09-25 00:0{index}:01+00",
                },
            )
        connection.execute(
            text(
                "INSERT INTO invoice_reconciliations (id,organization_id,invoice_id,"
                "extraction_id,overall_status,results_json) VALUES "
                "(:id,:organization_id,:invoice_id,:extraction_id,'match','{}')"
            ),
            {
                "id": reconciliation_id,
                "organization_id": organization_a,
                "invoice_id": invoice_a,
                "extraction_id": completed_ids[0],
            },
        )
    return LegacyExtractionData(
        organization_a=organization_a,
        organization_b=organization_b,
        user_a=user_a,
        invoice_a=invoice_a,
        invoice_b=invoice_b,
        document_a=document_a,
        completed_ids=completed_ids,
        failed_ids=failed_ids,
        reconciliation_id=reconciliation_id,
    )


@pytest.fixture(scope="module")
def migrated_extraction_database() -> tuple[Engine, LegacyExtractionData]:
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
        command.upgrade(config, "0015_m2_document_evidence")
        legacy = _seed_legacy(engine)
        command.upgrade(config, "0016_m2_immutable_extraction_attempts")
        yield engine, legacy
    finally:
        command.downgrade(config, "base")
        with engine.begin() as connection:
            connection.execute(text("DROP TABLE IF EXISTS alembic_version"))
        engine.dispose()
        if prior is None:
            os.environ.pop("MIGRATION_DATABASE_URL", None)
        else:
            os.environ["MIGRATION_DATABASE_URL"] = prior
        get_settings.cache_clear()


def test_source_chain_has_immutable_extraction_head():
    script = ScriptDirectory.from_config(Config("alembic.ini"))
    assert script.get_heads() == ["0026_controlled_employee_failure_authority"]
    assert (
        script.get_revision("0016_m2_immutable_extraction_attempts").down_revision
        == "0015_m2_document_evidence"
    )


def test_legacy_backfill_is_truthful(migrated_extraction_database):
    engine, legacy = migrated_extraction_database
    with engine.connect() as connection, connection.begin():
        _set_tenant(connection, legacy.organization_a)
        rows = connection.execute(
            text(
                "SELECT id,status,record_origin,requested_by_actor_type,"
                "requested_by_user_id,extractor_version,input_integrity_status,"
                "failure_stage,failure_code,failure_message,"
                "legacy_extracted_data,legacy_metadata_json,legacy_error_message "
                "FROM invoice_extractions ORDER BY created_at,id"
            )
        ).mappings().all()
        assert len(rows) == 5
        assert {row["id"] for row in rows} == set(
            legacy.completed_ids + legacy.failed_ids
        )
        assert {row["record_origin"] for row in rows} == {"LEGACY_MIGRATED"}
        assert {row["input_integrity_status"] for row in rows} == {"LEGACY_UNKNOWN"}
        assert all(row["requested_by_actor_type"] is None for row in rows)
        assert all(row["requested_by_user_id"] is None for row in rows)
        assert all(row["extractor_version"] is None for row in rows)
        failed = [row for row in rows if row["status"] == "FAILED"]
        assert len(failed) == 3
        assert {row["failure_stage"] for row in failed} == {"LEGACY_UNKNOWN"}
        assert all(row["failure_code"] is None for row in failed)
        assert all(row["failure_message"] is None for row in failed)
        assert all(row["legacy_error_message"] is not None for row in failed)

        assert connection.scalar(text("SELECT count(*) FROM extraction_fields")) == 14
        assert connection.scalar(
            text(
                "SELECT count(*) FROM extraction_fields "
                "WHERE field_name='currency' AND value_state='LEGACY_UNKNOWN' "
                "AND normalized_value_json IS NULL"
            )
        ) == 2
        assert connection.scalar(
            text(
                "SELECT count(*) FROM extraction_fields "
                "WHERE raw_value_json IS NOT NULL OR confidence IS NOT NULL"
            )
        ) == 0
        assert connection.scalar(text("SELECT count(*) FROM evidence_anchors")) == 0
        assert connection.scalar(
            text(
                "SELECT count(*) FROM invoice_reconciliations "
                "WHERE id=:id AND extraction_id=:extraction_id"
            ),
            {"id": legacy.reconciliation_id, "extraction_id": legacy.completed_ids[0]},
        ) == 1


def test_tables_rls_ownership_and_grants(migrated_extraction_database):
    engine, _ = migrated_extraction_database
    with engine.connect() as connection:
        rows = connection.execute(
            text(
                "SELECT c.relname,r.rolname,c.relrowsecurity,c.relforcerowsecurity "
                "FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace "
                "JOIN pg_roles r ON r.oid=c.relowner WHERE n.nspname='public' "
                "AND c.relname IN ('extraction_fields','evidence_anchors') "
                "ORDER BY c.relname"
            )
        ).all()
        assert rows == [
            ("evidence_anchors", "ap_employee_migration", True, True),
            ("extraction_fields", "ap_employee_migration", True, True),
        ]
        for table in ("extraction_fields", "evidence_anchors"):
            assert connection.scalar(
                text("SELECT has_table_privilege('ap_employee_user',:t,'SELECT')"),
                {"t": table},
            )
            assert connection.scalar(
                text("SELECT has_table_privilege('ap_employee_user',:t,'INSERT')"),
                {"t": table},
            )
            assert not connection.scalar(
                text("SELECT has_table_privilege('ap_employee_user',:t,'UPDATE')"),
                {"t": table},
            )
            assert not connection.scalar(
                text("SELECT has_table_privilege('ap_employee_user',:t,'DELETE')"),
                {"t": table},
            )
        assert connection.scalar(
            text("SELECT has_table_privilege('ap_employee_user','invoice_extractions','UPDATE')")
        )
        assert not connection.scalar(
            text("SELECT has_table_privilege('ap_employee_user','invoice_extractions','DELETE')")
        )


def _insert_live_processing(connection, legacy: LegacyExtractionData) -> UUID:
    extraction_id = uuid4()
    connection.execute(
        text(
            "INSERT INTO invoice_extractions (id,organization_id,invoice_id,"
            "document_id,status,provider,record_origin,requested_by_actor_type,"
            "requested_by_user_id,extractor_version,input_integrity_status,started_at) "
            "VALUES (:id,:organization_id,:invoice_id,:document_id,'PROCESSING',"
            "'fake','LIVE_EXTRACTION','HUMAN',:user_id,'test-v1','NOT_RECORDED',now())"
        ),
        {
            "id": extraction_id,
            "organization_id": legacy.organization_a,
            "invoice_id": legacy.invoice_a,
            "document_id": legacy.document_a,
            "user_id": legacy.user_a,
        },
    )
    return extraction_id


def _insert_complete_field_contract(
    connection,
    legacy: LegacyExtractionData,
    extraction_id: UUID,
) -> None:
    for name in (
        "vendor_name",
        "invoice_number",
        "invoice_date",
        "currency",
        "subtotal",
        "tax",
        "total",
    ):
        connection.execute(
            text(
                "INSERT INTO extraction_fields (id,organization_id,"
                "extraction_id,field_name,value_state,normalized_value_json) "
                "VALUES (:id,:organization_id,:extraction_id,:name,'PRESENT',"
                "to_jsonb('value'::text))"
            ),
            {
                "id": uuid4(),
                "organization_id": legacy.organization_a,
                "extraction_id": extraction_id,
                "name": name,
            },
        )


def _remove_committed_live_test_history(
    engine: Engine,
    legacy: LegacyExtractionData,
    extraction_ids: list[UUID],
) -> None:
    """Migration-authority cleanup limited to disposable test-created rows."""
    with engine.begin() as connection:
        _set_tenant(connection, legacy.organization_a)
        connection.execute(
            text("ALTER TABLE extraction_fields DISABLE TRIGGER USER")
        )
        connection.execute(
            text("ALTER TABLE invoice_extractions DISABLE TRIGGER USER")
        )
        try:
            connection.execute(
                text(
                    "DELETE FROM extraction_fields "
                    "WHERE organization_id=:organization_id "
                    "AND extraction_id = ANY(:extraction_ids)"
                ),
                {
                    "organization_id": legacy.organization_a,
                    "extraction_ids": extraction_ids,
                },
            )
            connection.execute(
                text(
                    "DELETE FROM invoice_extractions "
                    "WHERE organization_id=:organization_id "
                    "AND id = ANY(:extraction_ids)"
                ),
                {
                    "organization_id": legacy.organization_a,
                    "extraction_ids": extraction_ids,
                },
            )
        finally:
            connection.execute(
                text("ALTER TABLE invoice_extractions ENABLE TRIGGER USER")
            )
            connection.execute(
                text("ALTER TABLE extraction_fields ENABLE TRIGGER USER")
            )


def test_database_enforces_terminal_and_candidate_immutability(
    migrated_extraction_database,
):
    engine, legacy = migrated_extraction_database
    with engine.connect() as connection:
        transaction = connection.begin()
        try:
            _set_tenant(connection, legacy.organization_a)
            extraction_id = _insert_live_processing(connection, legacy)
            _insert_complete_field_contract(connection, legacy, extraction_id)
            connection.execute(
                text(
                    "UPDATE invoice_extractions SET status='COMPLETED',"
                    "input_integrity_status='HASH_VERIFIED',completed_at=now(),"
                    "validation_result_json='{}'::jsonb "
                    "WHERE id=:id"
                ),
                {"id": extraction_id},
            )
            for statement in (
                "UPDATE invoice_extractions SET status='FAILED' WHERE id=:id",
                "UPDATE extraction_fields SET field_name='tax' WHERE extraction_id=:id",
                "DELETE FROM extraction_fields WHERE extraction_id=:id",
                "INSERT INTO extraction_fields (id,organization_id,extraction_id,"
                "field_name,value_state) VALUES (:new_id,:organization_id,:id,"
                "'currency','NOT_OBSERVED')",
            ):
                nested = connection.begin_nested()
                with pytest.raises(DBAPIError):
                    connection.execute(
                        text(statement),
                        {
                            "id": extraction_id,
                            "new_id": uuid4(),
                            "organization_id": legacy.organization_a,
                        },
                    )
                nested.rollback()
        finally:
            transaction.rollback()


def test_direct_terminal_insert_and_cross_tenant_relationship_fail(
    migrated_extraction_database,
):
    engine, legacy = migrated_extraction_database
    with engine.connect() as connection:
        transaction = connection.begin()
        try:
            _set_tenant(connection, legacy.organization_a)
            terminal_savepoint = connection.begin_nested()
            with pytest.raises(DBAPIError):
                connection.execute(
                    text(
                        "INSERT INTO invoice_extractions (id,organization_id,invoice_id,"
                        "document_id,status,provider,record_origin,requested_by_actor_type,"
                        "requested_by_user_id,extractor_version,input_integrity_status,"
                        "started_at,completed_at) VALUES (:id,:organization_id,:invoice_id,"
                        ":document_id,'COMPLETED','fake','LIVE_EXTRACTION','HUMAN',"
                        ":user_id,'v1','HASH_VERIFIED',now(),now())"
                    ),
                    {
                        "id": uuid4(),
                        "organization_id": legacy.organization_a,
                        "invoice_id": legacy.invoice_a,
                        "document_id": legacy.document_a,
                        "user_id": legacy.user_a,
                    },
                )
            terminal_savepoint.rollback()

            cross_tenant_savepoint = connection.begin_nested()
            with pytest.raises(DBAPIError):
                connection.execute(
                    text(
                        "INSERT INTO invoice_extractions (id,organization_id,invoice_id,"
                        "document_id,status,provider,record_origin,requested_by_actor_type,"
                        "requested_by_user_id,extractor_version,input_integrity_status,"
                        "started_at) VALUES (:id,:organization_id,:invoice_id,:document_id,"
                        "'PROCESSING','fake','LIVE_EXTRACTION','HUMAN',:user_id,'v1',"
                        "'NOT_RECORDED',now())"
                    ),
                    {
                        "id": uuid4(),
                        "organization_id": legacy.organization_a,
                        "invoice_id": legacy.invoice_b,
                        "document_id": legacy.document_a,
                        "user_id": legacy.user_a,
                    },
                )
            cross_tenant_savepoint.rollback()
        finally:
            transaction.rollback()


def test_runtime_force_rls_and_immutable_child_grants(migrated_extraction_database):
    if TEST_RUNTIME_DATABASE_URL is None:
        pytest.skip("TEST_RUNTIME_DATABASE_URL is unavailable.")
    _engine, legacy = migrated_extraction_database
    migration_url = make_url(TEST_DATABASE_URL)
    runtime_url = make_url(TEST_RUNTIME_DATABASE_URL)
    assert runtime_url.get_backend_name() == "postgresql"
    assert runtime_url.database == migration_url.database
    assert runtime_url.host == migration_url.host
    assert runtime_url.port == migration_url.port
    assert runtime_url.username == "ap_employee_user"
    assert runtime_url.database not in {None, "ap_employee", "postgres", "template0", "template1"}
    runtime = create_engine(TEST_RUNTIME_DATABASE_URL, poolclass=NullPool)
    try:
        with runtime.connect() as connection:
            assert connection.scalar(text("SELECT count(*) FROM extraction_fields")) == 0
        with runtime.connect() as connection:
            transaction = connection.begin()
            try:
                _set_tenant(connection, legacy.organization_a)
                assert connection.scalar(text("SELECT count(*) FROM extraction_fields")) == 14
                with pytest.raises(DBAPIError):
                    connection.execute(text("DELETE FROM extraction_fields"))
            finally:
                transaction.rollback()
    finally:
        runtime.dispose()


def test_concurrent_attempt_starts_create_distinct_history(
    migrated_extraction_database,
):
    engine, legacy = migrated_extraction_database
    barrier = Barrier(2)

    def start_attempt() -> UUID:
        with engine.begin() as connection:
            _set_tenant(connection, legacy.organization_a)
            extraction_id = _insert_live_processing(connection, legacy)
            barrier.wait(timeout=10)
            return extraction_id

    extraction_ids: list[UUID] = []
    try:
        with ThreadPoolExecutor(max_workers=2) as executor:
            extraction_ids = list(executor.map(lambda _index: start_attempt(), range(2)))
        assert extraction_ids[0] != extraction_ids[1]
        with engine.connect() as connection, connection.begin():
            _set_tenant(connection, legacy.organization_a)
            assert connection.scalar(
                text(
                    "SELECT count(*) FROM invoice_extractions "
                    "WHERE organization_id=:organization_id "
                    "AND id = ANY(:extraction_ids) AND status='PROCESSING'"
                ),
                {
                    "organization_id": legacy.organization_a,
                    "extraction_ids": extraction_ids,
                },
            ) == 2
    finally:
        if extraction_ids:
            _remove_committed_live_test_history(engine, legacy, extraction_ids)


def test_concurrent_terminalization_produces_exactly_one_outcome(
    migrated_extraction_database,
):
    engine, legacy = migrated_extraction_database
    with engine.begin() as connection:
        _set_tenant(connection, legacy.organization_a)
        extraction_id = _insert_live_processing(connection, legacy)
        _insert_complete_field_contract(connection, legacy, extraction_id)

    barrier = Barrier(2)

    def complete_attempt(marker: str) -> str:
        try:
            with engine.begin() as connection:
                _set_tenant(connection, legacy.organization_a)
                barrier.wait(timeout=10)
                connection.execute(
                    text(
                        "UPDATE invoice_extractions SET status='COMPLETED',"
                        "input_integrity_status='HASH_VERIFIED',completed_at=now(),"
                        "validation_result_json=jsonb_build_object('marker',CAST(:marker AS text)) "
                        "WHERE id=:id AND organization_id=:organization_id"
                    ),
                    {
                        "id": extraction_id,
                        "organization_id": legacy.organization_a,
                        "marker": marker,
                    },
                )
            return "completed"
        except DBAPIError as exc:
            return f"rejected:{exc.orig}"

    try:
        with ThreadPoolExecutor(max_workers=2) as executor:
            results = list(executor.map(complete_attempt, ("one", "two")))
        assert results.count("completed") == 1, results
        assert sum(result.startswith("rejected:") for result in results) == 1, results
        with engine.connect() as connection, connection.begin():
            _set_tenant(connection, legacy.organization_a)
            row = connection.execute(
                text(
                    "SELECT status,completed_at,validation_result_json "
                    "FROM invoice_extractions WHERE id=:id"
                ),
                {"id": extraction_id},
            ).mappings().one()
            assert row["status"] == "COMPLETED"
            assert row["completed_at"] is not None
            assert row["validation_result_json"]["marker"] in {"one", "two"}
            assert connection.scalar(
                text(
                    "SELECT count(*) FROM extraction_fields "
                    "WHERE extraction_id=:id"
                ),
                {"id": extraction_id},
            ) == 7
    finally:
        _remove_committed_live_test_history(engine, legacy, [extraction_id])


def test_concurrent_anchor_append_cannot_cross_terminalization(
    migrated_extraction_database,
):
    engine, legacy = migrated_extraction_database
    with engine.begin() as connection:
        _set_tenant(connection, legacy.organization_a)
        extraction_id = _insert_live_processing(connection, legacy)
        _insert_complete_field_contract(connection, legacy, extraction_id)
        field_id = connection.scalar(
            text(
                "SELECT id FROM extraction_fields "
                "WHERE extraction_id=:extraction_id ORDER BY field_name LIMIT 1"
            ),
            {"extraction_id": extraction_id},
        )

    terminal_update_executed = Event()
    allow_terminal_commit = Event()
    anchor_insert_started = Event()

    def terminalize() -> str:
        with engine.begin() as connection:
            _set_tenant(connection, legacy.organization_a)
            connection.execute(
                text(
                    "UPDATE invoice_extractions SET status='COMPLETED',"
                    "input_integrity_status='HASH_VERIFIED',completed_at=now(),"
                    "validation_result_json='{}'::jsonb "
                    "WHERE id=:id AND organization_id=:organization_id"
                ),
                {
                    "id": extraction_id,
                    "organization_id": legacy.organization_a,
                },
            )
            terminal_update_executed.set()
            assert allow_terminal_commit.wait(timeout=10)
        return "completed"

    def append_anchor() -> str:
        assert terminal_update_executed.wait(timeout=10)
        try:
            with engine.begin() as connection:
                _set_tenant(connection, legacy.organization_a)
                anchor_insert_started.set()
                connection.execute(
                    text(
                        "INSERT INTO evidence_anchors (id,organization_id,"
                        "extraction_field_id,anchor_position,page_number) "
                        "VALUES (:id,:organization_id,:field_id,1,1)"
                    ),
                    {
                        "id": uuid4(),
                        "organization_id": legacy.organization_a,
                        "field_id": field_id,
                    },
                )
            return "inserted"
        except DBAPIError:
            return "rejected"

    try:
        with ThreadPoolExecutor(max_workers=2) as executor:
            terminal_future = executor.submit(terminalize)
            anchor_future = executor.submit(append_anchor)
            assert anchor_insert_started.wait(timeout=10)
            allow_terminal_commit.set()
            assert terminal_future.result(timeout=10) == "completed"
            assert anchor_future.result(timeout=10) == "rejected"
        with engine.connect() as connection, connection.begin():
            _set_tenant(connection, legacy.organization_a)
            assert connection.scalar(
                text(
                    "SELECT count(*) FROM evidence_anchors "
                    "WHERE extraction_field_id=:field_id"
                ),
                {"field_id": field_id},
            ) == 0
    finally:
        allow_terminal_commit.set()
        _remove_committed_live_test_history(engine, legacy, [extraction_id])


def test_guarded_downgrade_refuses_live_history(migrated_extraction_database):
    engine, legacy = migrated_extraction_database
    migration = _load_migration()
    with engine.connect() as connection:
        transaction = connection.begin()
        try:
            _set_tenant(connection, legacy.organization_a)
            _insert_live_processing(connection, legacy)
            with Operations.context(MigrationContext.configure(connection)):
                with pytest.raises(RuntimeError, match="Refusing to downgrade"):
                    migration._assert_downgrade_safe()
        finally:
            transaction.rollback()


def test_legacy_only_actual_downgrade_and_reupgrade_are_lossless(
    migrated_extraction_database,
):
    engine, legacy = migrated_extraction_database
    config = Config("alembic.ini")
    command.downgrade(config, "0015_m2_document_evidence")
    try:
        with engine.connect() as connection, connection.begin():
            _set_tenant(connection, legacy.organization_a)
            rows = connection.execute(
                text(
                    "SELECT id,status,extracted_data,metadata_json,error_message "
                    "FROM invoice_extractions ORDER BY created_at,id"
                )
            ).mappings().all()
            assert len(rows) == 5
            assert sum(row["extracted_data"] is not None for row in rows) == 2
            assert sum(row["metadata_json"] is not None for row in rows) == 2
            assert sum(row["error_message"] is not None for row in rows) == 3
    finally:
        command.upgrade(config, "0016_m2_immutable_extraction_attempts")
