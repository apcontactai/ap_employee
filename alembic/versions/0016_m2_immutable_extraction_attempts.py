"""Add immutable extraction attempts and candidate evidence.

Revision ID: 0016_m2_immutable_extraction_attempts
Revises: 0015_m2_document_evidence
"""

from __future__ import annotations

from collections.abc import Mapping
from uuid import uuid4

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "0016_m2_immutable_extraction_attempts"
down_revision = "0015_m2_document_evidence"
branch_labels = None
depends_on = None


TENANT_SETTING = "app.current_organization_id"
MIGRATION_ROLE = "ap_employee_migration"
RUNTIME_ROLE = "ap_employee_user"
FIELD_NAMES = (
    "vendor_name",
    "invoice_number",
    "invoice_date",
    "currency",
    "subtotal",
    "tax",
    "total",
)


def _require_postgresql() -> None:
    if op.get_bind().dialect.name != "postgresql":
        raise RuntimeError(
            "0016_m2_immutable_extraction_attempts must be executed against PostgreSQL."
        )


def _organization_ids() -> list[object]:
    return list(
        op.get_bind().scalars(sa.text("SELECT id FROM organizations ORDER BY id"))
    )


def _set_tenant(organization_id: object) -> None:
    op.get_bind().execute(
        sa.text("SELECT set_config(:setting_name, :organization_id, true)"),
        {
            "setting_name": TENANT_SETTING,
            "organization_id": str(organization_id),
        },
    )


def _clear_tenant() -> None:
    op.get_bind().execute(
        sa.text("SELECT set_config(:setting_name, '', true)"),
        {"setting_name": TENANT_SETTING},
    )


def _enable_tenant_rls(table: str) -> None:
    tenant_expression = (
        "organization_id = "
        f"NULLIF(current_setting('{TENANT_SETTING}', true), '')::uuid"
    )
    op.execute(
        f'CREATE POLICY "tenant_isolation_{table}" ON "{table}" '
        f"USING ({tenant_expression}) WITH CHECK ({tenant_expression})"
    )
    op.execute(f'ALTER TABLE "{table}" ENABLE ROW LEVEL SECURITY')
    op.execute(f'ALTER TABLE "{table}" FORCE ROW LEVEL SECURITY')


def _backfill_legacy_attempts() -> None:
    bind = op.get_bind()
    jsonb_bind = sa.bindparam(
        "normalized", type_=postgresql.JSONB(none_as_null=True)
    )
    insert_field = sa.text(
        "INSERT INTO extraction_fields ("
        "id, organization_id, extraction_id, field_name, value_state, "
        "raw_value_json, normalized_value_json, confidence"
        ") VALUES ("
        ":id, :organization_id, :extraction_id, :field_name, :value_state, "
        "NULL, :normalized, NULL)"
    ).bindparams(jsonb_bind)

    for organization_id in _organization_ids():
        _set_tenant(organization_id)
        bind.execute(
            sa.text(
                "UPDATE invoice_extractions SET "
                "record_origin='LEGACY_MIGRATED', "
                "requested_by_actor_type=NULL, requested_by_user_id=NULL, "
                "extractor_version=NULL, input_integrity_status='LEGACY_UNKNOWN', "
                "provider_metadata_json=CASE "
                " WHEN legacy_metadata_json IS NOT NULL "
                "  AND json_typeof(legacy_metadata_json)='object' "
                " THEN legacy_metadata_json::jsonb - 'validation' ELSE NULL END, "
                "validation_result_json=CASE "
                " WHEN legacy_metadata_json IS NOT NULL "
                "  AND json_typeof(legacy_metadata_json)='object' "
                "  AND json_typeof(legacy_metadata_json->'validation')='object' "
                " THEN (legacy_metadata_json->'validation')::jsonb ELSE NULL END, "
                "failure_stage=CASE WHEN status='FAILED' "
                " THEN 'LEGACY_UNKNOWN' ELSE NULL END, "
                "failure_code=NULL, failure_message=NULL "
                "WHERE organization_id=:organization_id"
            ),
            {"organization_id": organization_id},
        )

        rows = list(
            bind.execute(
                sa.text(
                    "SELECT id, legacy_extracted_data FROM invoice_extractions "
                    "WHERE organization_id=:organization_id ORDER BY id"
                ),
                {"organization_id": organization_id},
            ).mappings()
        )
        expected_field_count = 0
        for row in rows:
            payload = row["legacy_extracted_data"]
            if not isinstance(payload, Mapping):
                continue
            for field_name in sorted(payload):
                if len(field_name) > 128:
                    raise RuntimeError(
                        "Legacy extraction field name exceeds the supported bound."
                    )
                value = payload[field_name]
                expected_field_count += 1
                bind.execute(
                    insert_field,
                    {
                        "id": uuid4(),
                        "organization_id": organization_id,
                        "extraction_id": row["id"],
                        "field_name": field_name,
                        "value_state": (
                            "LEGACY_UNKNOWN" if value is None else "PRESENT"
                        ),
                        "normalized": value,
                    },
                )

        actual_field_count = bind.scalar(
            sa.text(
                "SELECT count(*) FROM extraction_fields "
                "WHERE organization_id=:organization_id"
            ),
            {"organization_id": organization_id},
        )
        unmigrated = bind.scalar(
            sa.text(
                "SELECT count(*) FROM invoice_extractions "
                "WHERE organization_id=:organization_id "
                "AND (record_origin IS NULL OR input_integrity_status IS NULL)"
            ),
            {"organization_id": organization_id},
        )
        if actual_field_count != expected_field_count or unmigrated:
            raise RuntimeError("Legacy extraction candidate backfill verification failed.")
    _clear_tenant()


def _create_immutability_triggers() -> None:
    op.execute(
        """
        CREATE FUNCTION enforce_invoice_extraction_history() RETURNS trigger
        LANGUAGE plpgsql AS $$
        DECLARE field_count integer;
        BEGIN
            IF TG_OP = 'INSERT' THEN
                IF NEW.record_origin <> 'LIVE_EXTRACTION'
                   OR NEW.status::text <> 'PROCESSING'
                   OR NEW.completed_at IS NOT NULL THEN
                    RAISE EXCEPTION 'new extraction attempts must start as live processing records';
                END IF;
                RETURN NEW;
            END IF;

            IF OLD.record_origin <> 'LIVE_EXTRACTION' THEN
                RAISE EXCEPTION 'legacy extraction history is immutable';
            END IF;
            IF OLD.status::text <> 'PROCESSING'
               OR NEW.status::text NOT IN ('COMPLETED', 'FAILED') THEN
                RAISE EXCEPTION 'extraction attempt may terminalize exactly once';
            END IF;
            IF NEW.id IS DISTINCT FROM OLD.id
               OR NEW.organization_id IS DISTINCT FROM OLD.organization_id
               OR NEW.invoice_id IS DISTINCT FROM OLD.invoice_id
               OR NEW.document_id IS DISTINCT FROM OLD.document_id
               OR NEW.record_origin IS DISTINCT FROM OLD.record_origin
               OR NEW.requested_by_actor_type IS DISTINCT FROM OLD.requested_by_actor_type
               OR NEW.requested_by_user_id IS DISTINCT FROM OLD.requested_by_user_id
               OR NEW.provider IS DISTINCT FROM OLD.provider
               OR NEW.extractor_version IS DISTINCT FROM OLD.extractor_version
               OR NEW.started_at IS DISTINCT FROM OLD.started_at
               OR NEW.created_at IS DISTINCT FROM OLD.created_at
               OR NEW.legacy_extracted_data::jsonb
                    IS DISTINCT FROM OLD.legacy_extracted_data::jsonb
               OR NEW.legacy_metadata_json::jsonb
                    IS DISTINCT FROM OLD.legacy_metadata_json::jsonb
               OR NEW.legacy_error_message IS DISTINCT FROM OLD.legacy_error_message THEN
                RAISE EXCEPTION 'extraction attempt identity and provenance are immutable';
            END IF;

            SELECT count(*) INTO field_count
            FROM extraction_fields
            WHERE extraction_id=OLD.id AND organization_id=OLD.organization_id;
            IF NEW.status::text = 'COMPLETED' AND field_count <> 7 THEN
                RAISE EXCEPTION 'completed live extraction requires the complete field contract';
            END IF;
            IF NEW.status::text = 'FAILED' AND field_count <> 0 THEN
                RAISE EXCEPTION 'failed live extraction cannot retain candidate fields';
            END IF;
            RETURN NEW;
        END
        $$
        """
    )
    op.execute(
        "CREATE TRIGGER trg_invoice_extraction_history "
        "BEFORE INSERT OR UPDATE ON invoice_extractions "
        "FOR EACH ROW EXECUTE FUNCTION enforce_invoice_extraction_history()"
    )
    op.execute(
        """
        CREATE FUNCTION enforce_extraction_field_history() RETURNS trigger
        LANGUAGE plpgsql AS $$
        DECLARE parent_status text;
        BEGIN
            IF TG_OP <> 'INSERT' THEN
                RAISE EXCEPTION 'extraction candidate fields are immutable';
            END IF;
            SELECT status::text INTO parent_status
            FROM invoice_extractions
            WHERE id=NEW.extraction_id AND organization_id=NEW.organization_id
            FOR UPDATE;
            IF parent_status IS DISTINCT FROM 'PROCESSING' THEN
                RAISE EXCEPTION 'candidate fields may only be appended while processing';
            END IF;
            RETURN NEW;
        END
        $$
        """
    )
    op.execute(
        "CREATE TRIGGER trg_extraction_field_history "
        "BEFORE INSERT OR UPDATE OR DELETE ON extraction_fields "
        "FOR EACH ROW EXECUTE FUNCTION enforce_extraction_field_history()"
    )
    op.execute(
        """
        CREATE FUNCTION enforce_evidence_anchor_history() RETURNS trigger
        LANGUAGE plpgsql AS $$
        DECLARE parent_status text;
        BEGIN
            IF TG_OP <> 'INSERT' THEN
                RAISE EXCEPTION 'candidate evidence anchors are immutable';
            END IF;
            SELECT e.status::text INTO parent_status
            FROM extraction_fields f
            JOIN invoice_extractions e
              ON e.id=f.extraction_id AND e.organization_id=f.organization_id
            WHERE f.id=NEW.extraction_field_id
              AND f.organization_id=NEW.organization_id
            FOR UPDATE OF e;
            IF parent_status IS DISTINCT FROM 'PROCESSING' THEN
                RAISE EXCEPTION 'evidence anchors may only be appended while processing';
            END IF;
            RETURN NEW;
        END
        $$
        """
    )
    op.execute(
        "CREATE TRIGGER trg_evidence_anchor_history "
        "BEFORE INSERT OR UPDATE OR DELETE ON evidence_anchors "
        "FOR EACH ROW EXECUTE FUNCTION enforce_evidence_anchor_history()"
    )


def _drop_immutability_triggers() -> None:
    op.execute("DROP TRIGGER trg_evidence_anchor_history ON evidence_anchors")
    op.execute("DROP FUNCTION enforce_evidence_anchor_history()")
    op.execute("DROP TRIGGER trg_extraction_field_history ON extraction_fields")
    op.execute("DROP FUNCTION enforce_extraction_field_history()")
    op.execute("DROP TRIGGER trg_invoice_extraction_history ON invoice_extractions")
    op.execute("DROP FUNCTION enforce_invoice_extraction_history()")


def _assert_downgrade_safe() -> None:
    bind = op.get_bind()
    for organization_id in _organization_ids():
        _set_tenant(organization_id)
        unsafe = bind.scalar(
            sa.text(
                "SELECT EXISTS ("
                " SELECT 1 FROM invoice_extractions e "
                " WHERE e.organization_id=:organization_id "
                " AND (e.record_origin <> 'LEGACY_MIGRATED' "
                " OR e.requested_by_actor_type IS NOT NULL "
                " OR e.requested_by_user_id IS NOT NULL "
                " OR e.extractor_version IS NOT NULL "
                " OR e.input_integrity_status <> 'LEGACY_UNKNOWN' "
                " OR e.failure_code IS NOT NULL OR e.failure_message IS NOT NULL "
                " OR (e.status='FAILED' AND e.failure_stage <> 'LEGACY_UNKNOWN') "
                " OR (e.status<>'FAILED' AND e.failure_stage IS NOT NULL))"
                ") OR EXISTS ("
                " SELECT 1 FROM evidence_anchors a "
                " WHERE a.organization_id=:organization_id"
                ") OR EXISTS ("
                " SELECT 1 FROM extraction_fields f "
                " JOIN invoice_extractions e ON e.id=f.extraction_id "
                " AND e.organization_id=f.organization_id "
                " WHERE f.organization_id=:organization_id "
                " AND (f.raw_value_json IS NOT NULL OR f.confidence IS NOT NULL "
                " OR f.value_state NOT IN ('PRESENT','LEGACY_UNKNOWN') "
                " OR NOT (e.legacy_extracted_data::jsonb ? f.field_name) "
                " OR (f.value_state='PRESENT' AND "
                "     f.normalized_value_json IS DISTINCT FROM "
                "     e.legacy_extracted_data::jsonb->f.field_name) "
                " OR (f.value_state='LEGACY_UNKNOWN' AND "
                "     e.legacy_extracted_data::jsonb->f.field_name <> 'null'::jsonb))"
                ")"
            ),
            {"organization_id": organization_id},
        )
        expected = bind.scalar(
            sa.text(
                "SELECT count(*) FROM invoice_extractions e "
                "CROSS JOIN LATERAL "
                "jsonb_object_keys(e.legacy_extracted_data::jsonb) AS field_name "
                "WHERE e.organization_id=:organization_id "
                "AND e.legacy_extracted_data IS NOT NULL "
                "AND json_typeof(e.legacy_extracted_data)='object'"
            ),
            {"organization_id": organization_id},
        )
        actual = bind.scalar(
            sa.text(
                "SELECT count(*) FROM extraction_fields "
                "WHERE organization_id=:organization_id"
            ),
            {"organization_id": organization_id},
        )
        if unsafe or expected != actual:
            raise RuntimeError(
                "Refusing to downgrade 0016_m2_immutable_extraction_attempts "
                "because doing so would discard or misrepresent extraction history."
            )
    _clear_tenant()


def upgrade() -> None:
    _require_postgresql()

    # The accepted descriptive revision identifier exceeds Alembic's historic
    # VARCHAR(32) default. Widen metadata before Alembic records this revision.
    # It intentionally remains widened after downgrade so the running 0016
    # identifier can be replaced by Alembic only after downgrade() returns.
    op.alter_column(
        "alembic_version",
        "version_num",
        existing_type=sa.String(32),
        type_=sa.String(64),
        existing_nullable=False,
    )

    op.alter_column("invoice_extractions", "extracted_data", new_column_name="legacy_extracted_data")
    op.alter_column("invoice_extractions", "metadata_json", new_column_name="legacy_metadata_json")
    op.alter_column("invoice_extractions", "error_message", new_column_name="legacy_error_message")

    op.add_column("invoice_extractions", sa.Column("record_origin", sa.String(32)))
    op.add_column("invoice_extractions", sa.Column("requested_by_actor_type", sa.String(32)))
    op.add_column("invoice_extractions", sa.Column("requested_by_user_id", sa.Uuid()))
    op.add_column("invoice_extractions", sa.Column("extractor_version", sa.String(100)))
    op.add_column("invoice_extractions", sa.Column("input_integrity_status", sa.String(32)))
    op.add_column("invoice_extractions", sa.Column("provider_metadata_json", postgresql.JSONB(none_as_null=True)))
    op.add_column("invoice_extractions", sa.Column("validation_result_json", postgresql.JSONB(none_as_null=True)))
    op.add_column("invoice_extractions", sa.Column("failure_stage", sa.String(32)))
    op.add_column("invoice_extractions", sa.Column("failure_code", sa.String(64)))
    op.add_column("invoice_extractions", sa.Column("failure_message", sa.String(512)))
    op.create_foreign_key(
        "fk_invoice_extractions_requested_by_user",
        "invoice_extractions",
        "users",
        ["requested_by_user_id"],
        ["id"],
        ondelete="RESTRICT",
    )

    op.create_table(
        "extraction_fields",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("extraction_id", sa.Uuid(), nullable=False),
        sa.Column("field_name", sa.String(128), nullable=False),
        sa.Column("value_state", sa.String(32), nullable=False),
        sa.Column("raw_value_json", postgresql.JSONB(none_as_null=True)),
        sa.Column("normalized_value_json", postgresql.JSONB(none_as_null=True)),
        sa.Column("confidence", sa.Numeric(5, 4)),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("id", "organization_id", name="uq_extraction_fields_id_organization"),
        sa.UniqueConstraint("extraction_id", "field_name", "organization_id", name="uq_extraction_fields_attempt_name_organization"),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["extraction_id", "organization_id"], ["invoice_extractions.id", "invoice_extractions.organization_id"], ondelete="RESTRICT", name="fk_extraction_fields_attempt_organization"),
        sa.CheckConstraint("field_name IN ('vendor_name','invoice_number','invoice_date','currency','subtotal','tax','total')", name="ck_extraction_fields_supported_name"),
        sa.CheckConstraint("value_state IN ('PRESENT','NOT_OBSERVED','LEGACY_UNKNOWN')", name="ck_extraction_fields_value_state"),
        sa.CheckConstraint("(value_state='PRESENT' AND normalized_value_json IS NOT NULL) OR (value_state IN ('NOT_OBSERVED','LEGACY_UNKNOWN') AND normalized_value_json IS NULL)", name="ck_extraction_fields_value_shape"),
        sa.CheckConstraint("confidence IS NULL OR (confidence >= 0 AND confidence <= 1)", name="ck_extraction_fields_confidence"),
    )
    op.create_index("ix_extraction_fields_organization_id", "extraction_fields", ["organization_id"])
    op.create_index("ix_extraction_fields_extraction_id", "extraction_fields", ["extraction_id"])

    op.create_table(
        "evidence_anchors",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("extraction_field_id", sa.Uuid(), nullable=False),
        sa.Column("anchor_position", sa.Integer(), nullable=False),
        sa.Column("page_number", sa.Integer()),
        sa.Column("source_text", sa.String(4000)),
        sa.Column("location_schema", sa.String(100)),
        sa.Column("location_json", postgresql.JSONB(none_as_null=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("id", "organization_id", name="uq_evidence_anchors_id_organization"),
        sa.UniqueConstraint("extraction_field_id", "anchor_position", "organization_id", name="uq_evidence_anchors_field_position_organization"),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["extraction_field_id", "organization_id"], ["extraction_fields.id", "extraction_fields.organization_id"], ondelete="RESTRICT", name="fk_evidence_anchors_field_organization"),
        sa.CheckConstraint("anchor_position > 0", name="ck_evidence_anchors_position_positive"),
        sa.CheckConstraint("page_number IS NULL OR page_number > 0", name="ck_evidence_anchors_page_positive"),
        sa.CheckConstraint("source_text IS NULL OR length(trim(source_text)) > 0", name="ck_evidence_anchors_source_text_nonempty"),
        sa.CheckConstraint("(location_schema IS NULL AND location_json IS NULL) OR (location_schema IS NOT NULL AND length(trim(location_schema)) > 0 AND location_json IS NOT NULL)", name="ck_evidence_anchors_location_pair"),
        sa.CheckConstraint("page_number IS NOT NULL OR source_text IS NOT NULL OR location_schema IS NOT NULL", name="ck_evidence_anchors_meaningful"),
    )
    op.create_index("ix_evidence_anchors_organization_id", "evidence_anchors", ["organization_id"])
    op.create_index("ix_evidence_anchors_extraction_field_id", "evidence_anchors", ["extraction_field_id"])

    for table in ("extraction_fields", "evidence_anchors"):
        op.execute(f'ALTER TABLE "{table}" OWNER TO {MIGRATION_ROLE}')
        _enable_tenant_rls(table)

    _backfill_legacy_attempts()
    op.alter_column("invoice_extractions", "record_origin", nullable=False)
    op.alter_column("invoice_extractions", "input_integrity_status", nullable=False)

    op.create_check_constraint("ck_invoice_extractions_record_origin", "invoice_extractions", "record_origin IN ('LEGACY_MIGRATED','LIVE_EXTRACTION')")
    op.create_check_constraint("ck_invoice_extractions_input_integrity", "invoice_extractions", "input_integrity_status IN ('NOT_RECORDED','HASH_VERIFIED','LEGACY_SIZE_VERIFIED','FAILED','LEGACY_UNKNOWN')")
    op.create_check_constraint("ck_invoice_extractions_failure_stage", "invoice_extractions", "failure_stage IS NULL OR failure_stage IN ('DOCUMENT_READ','DOCUMENT_VALIDATION','PROVIDER','PROVIDER_RESULT','NORMALIZATION','LEGACY_UNKNOWN')")
    op.create_check_constraint("ck_invoice_extractions_actor_user", "invoice_extractions", "(requested_by_actor_type='HUMAN' AND requested_by_user_id IS NOT NULL) OR (requested_by_actor_type IS NULL AND requested_by_user_id IS NULL)")
    op.create_check_constraint("ck_invoice_extractions_live_provenance", "invoice_extractions", "record_origin <> 'LIVE_EXTRACTION' OR (status <> 'PENDING' AND requested_by_actor_type='HUMAN' AND requested_by_user_id IS NOT NULL AND provider IS NOT NULL AND length(trim(provider)) > 0 AND extractor_version IS NOT NULL AND length(trim(extractor_version)) > 0 AND started_at IS NOT NULL AND legacy_extracted_data IS NULL AND legacy_metadata_json IS NULL AND legacy_error_message IS NULL)")
    op.create_check_constraint("ck_invoice_extractions_legacy_provenance", "invoice_extractions", "record_origin <> 'LEGACY_MIGRATED' OR (requested_by_actor_type IS NULL AND requested_by_user_id IS NULL AND extractor_version IS NULL AND input_integrity_status='LEGACY_UNKNOWN')")
    op.create_check_constraint("ck_invoice_extractions_terminal_shape", "invoice_extractions", "record_origin='LEGACY_MIGRATED' OR ((status IN ('PENDING','PROCESSING') AND completed_at IS NULL AND failure_stage IS NULL AND failure_code IS NULL AND failure_message IS NULL) OR (status='COMPLETED' AND completed_at IS NOT NULL AND failure_stage IS NULL AND failure_code IS NULL AND failure_message IS NULL) OR (status='FAILED' AND completed_at IS NOT NULL AND failure_stage IS NOT NULL))")
    op.create_check_constraint("ck_invoice_extractions_live_outcome", "invoice_extractions", "record_origin <> 'LIVE_EXTRACTION' OR ((status='PROCESSING' AND input_integrity_status='NOT_RECORDED' AND validation_result_json IS NULL) OR (status='COMPLETED' AND input_integrity_status IN ('HASH_VERIFIED','LEGACY_SIZE_VERIFIED') AND validation_result_json IS NOT NULL) OR (status='FAILED' AND input_integrity_status IN ('FAILED','HASH_VERIFIED','LEGACY_SIZE_VERIFIED') AND failure_code IS NOT NULL AND failure_message IS NOT NULL))")
    op.create_check_constraint("ck_invoice_extractions_timestamp_order", "invoice_extractions", "started_at IS NULL OR completed_at IS NULL OR completed_at >= started_at")
    op.create_check_constraint("ck_invoice_extractions_failure_code_nonempty", "invoice_extractions", "failure_code IS NULL OR length(trim(failure_code)) > 0")
    op.create_check_constraint("ck_invoice_extractions_failure_message_nonempty", "invoice_extractions", "failure_message IS NULL OR length(trim(failure_message)) > 0")
    op.create_index("ix_invoice_extractions_org_invoice_latest", "invoice_extractions", ["organization_id", "invoice_id", sa.text("created_at DESC"), sa.text("id DESC")])

    _create_immutability_triggers()
    op.execute(f"REVOKE ALL PRIVILEGES ON TABLE invoice_extractions, extraction_fields, evidence_anchors FROM {RUNTIME_ROLE}")
    op.execute(f"GRANT SELECT, INSERT ON TABLE invoice_extractions, extraction_fields, evidence_anchors TO {RUNTIME_ROLE}")
    op.execute(f"GRANT UPDATE ON TABLE invoice_extractions TO {RUNTIME_ROLE}")


def downgrade() -> None:
    _require_postgresql()
    _assert_downgrade_safe()
    _drop_immutability_triggers()

    for table in ("evidence_anchors", "extraction_fields"):
        op.execute(f'ALTER TABLE "{table}" NO FORCE ROW LEVEL SECURITY')
        op.execute(f'ALTER TABLE "{table}" DISABLE ROW LEVEL SECURITY')
        op.execute(f'DROP POLICY "tenant_isolation_{table}" ON "{table}"')

    op.drop_table("evidence_anchors")
    op.drop_table("extraction_fields")
    op.drop_index("ix_invoice_extractions_org_invoice_latest", table_name="invoice_extractions")
    for constraint in (
        "ck_invoice_extractions_failure_message_nonempty",
        "ck_invoice_extractions_failure_code_nonempty",
        "ck_invoice_extractions_terminal_shape",
        "ck_invoice_extractions_timestamp_order",
        "ck_invoice_extractions_live_outcome",
        "ck_invoice_extractions_legacy_provenance",
        "ck_invoice_extractions_live_provenance",
        "ck_invoice_extractions_actor_user",
        "ck_invoice_extractions_failure_stage",
        "ck_invoice_extractions_input_integrity",
        "ck_invoice_extractions_record_origin",
    ):
        op.drop_constraint(constraint, "invoice_extractions", type_="check")
    op.drop_constraint("fk_invoice_extractions_requested_by_user", "invoice_extractions", type_="foreignkey")
    for column in (
        "failure_message",
        "failure_code",
        "failure_stage",
        "validation_result_json",
        "provider_metadata_json",
        "input_integrity_status",
        "extractor_version",
        "requested_by_user_id",
        "requested_by_actor_type",
        "record_origin",
    ):
        op.drop_column("invoice_extractions", column)
    op.alter_column("invoice_extractions", "legacy_error_message", new_column_name="error_message")
    op.alter_column("invoice_extractions", "legacy_metadata_json", new_column_name="metadata_json")
    op.alter_column("invoice_extractions", "legacy_extracted_data", new_column_name="extracted_data")
    op.execute(f"REVOKE ALL PRIVILEGES ON TABLE invoice_extractions FROM {RUNTIME_ROLE}")
    op.execute(f"GRANT SELECT, INSERT, UPDATE ON TABLE invoice_extractions TO {RUNTIME_ROLE}")
