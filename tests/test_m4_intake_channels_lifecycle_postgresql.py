"""Fresh and populated-human lifecycle, both accepted owner profiles, TEST only."""

from hashlib import sha256
import json
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session
from app.db.migration_target import verify_test_identities
from tests.test_m4_intake_channels_postgresql import migrate, HEAD, PARENT
from tests.test_review_runtime_authority_postgresql import pg, work, source, profile
from tests import test_m4_document_review_postgresql as accepted
from app.services.document_review import read_review


def test_fresh_upgrade_through_0033_and_empty_downgrade_reupgrade():
    urls = verify_test_identities()
    engine = create_engine(urls["TEST_DATABASE_URL"], hide_parameters=True)
    try:
        with engine.connect() as db:
            assert not db.scalar(
                text(
                    "SELECT count(*) FROM pg_class WHERE relnamespace='public'::regnamespace AND relkind='r'"
                )
            )
        migrate("upgrade", HEAD)
        migrate("downgrade", PARENT)
        migrate("upgrade", HEAD)
        with engine.connect() as db:
            assert db.scalar(text("SELECT version_num FROM alembic_version")) == HEAD
    finally:
        migrate("downgrade", "base")
        with engine.begin() as db:
            db.execute(text("DROP TABLE alembic_version"))
        engine.dispose()


def fingerprint(pg, work):
    with pg.migration.connect() as db:
        db.execute(
            text("SELECT set_config('app.current_organization_id',:org,true)"),
            {"org": str(work.a.organization_id)},
        )
        data = {
            t: db.execute(
                text(
                    "SELECT to_jsonb(t)-ARRAY['service_identity_id','inbound_message_id','source_system','external_reference'] FROM public."
                    + t
                    + " t WHERE organization_id=:org ORDER BY to_jsonb(t)::text"
                ),
                {"org": work.a.organization_id},
            )
            .scalars()
            .all()
            for t in (
                "intake_submissions",
                "intake_attachments",
                "intake_stored_objects",
                "documents",
                "document_content_identities",
                "invoice_versions",
                "invoice_line_versions",
                "document_reviews",
                "document_review_revisions",
                "document_promotions",
            )
        }
    return sha256(json.dumps(data, sort_keys=True, default=str).encode()).hexdigest()


def test_historical_human_financial_evidence_survives_0033_lifecycle(
    pg, work, source, profile
):
    opened = accepted.initialize(pg, work, source)
    accepted.promote(pg, work, source, accepted.save(pg, work, source, opened))
    before = fingerprint(pg, work)
    migrate("upgrade", HEAD)
    try:
        assert fingerprint(pg, work) == before
        with Session(pg.runtime) as db:
            assert (
                read_review(db, tenant=work.a, document_id=source[0])["state"]
                == "PROMOTED"
            )
    finally:
        migrate("downgrade", PARENT)
    assert fingerprint(pg, work) == before
    migrate("upgrade", HEAD)
    try:
        assert fingerprint(pg, work) == before
    finally:
        migrate("downgrade", PARENT)
