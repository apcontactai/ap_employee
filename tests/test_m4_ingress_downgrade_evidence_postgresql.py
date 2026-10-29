"""Job-only evidence must refuse downgrade without a tenant GUC, both owners."""

from datetime import datetime, timezone
from types import SimpleNamespace
from uuid import uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.domain.models import BackgroundJob, Organization
from tests.test_m4_intake_channels_postgresql import pg, work, migrate, HEAD, PARENT
from tests.test_review_runtime_authority_postgresql import topology


@pytest.mark.parametrize("owner", ["ap_employee_migration", "postgres"])
@pytest.mark.parametrize("tenant_context", ["", "unrelated"])
def test_job_only_refusal_is_tenant_complete_and_transactional(pg, owner, tenant_context):
    with topology(SimpleNamespace(urls=pg.urls), owner):
        with Session(pg.engine) as db:
            org = Organization(name="Synthetic protected job-only evidence")
            db.add(org)
            db.flush()
            db.execute(text("SELECT set_config('app.current_organization_id',:org,true)"), {"org": str(org.id)})
            job = BackgroundJob(organization_id=org.id, job_type="EMAIL_INTAKE", payload_version=1,
                payload={"inbound_message_id": str(uuid4()), "recovery_generation": 0},
                correlation_id=uuid4(), idempotency_key="synthetic-job-only", max_attempts=3,
                run_after=datetime.now(timezone.utc), timeout_seconds=300)
            db.add(job)
            db.flush()
            org_id, job_id = org.id, job.id
            db.commit()
        try:
            with pg.engine.connect() as db:
                db.execute(text("SELECT set_config('app.current_organization_id',:org,true)"),
                           {"org": "" if not tenant_context else str(uuid4())})
                assert db.scalar(text("SELECT count(*) FROM background_jobs WHERE job_type='EMAIL_INTAKE'")) == 0
                assert db.scalar(text("SELECT count(*) FROM email_intake_routes")) == 0
                assert db.scalar(text("SELECT count(*) FROM service_identities")) == 0
                assert db.scalar(text("SELECT count(*) FROM inbound_messages")) == 0
            # Fresh guarded migration subprocess has no tenant settings, exactly
            # the incident shape. No app settings can choose its target.
            result = migrate("downgrade", PARENT, check=False)
            assert result.returncode != 0 and "INGRESS_DOWNGRADE_PROTECTED_EVIDENCE" in result.stderr
            with pg.engine.connect() as db:
                assert db.scalar(text("SELECT version_num FROM alembic_version")) == HEAD
                assert db.scalar(text("SELECT count(*) FROM pg_policies WHERE policyname='ingress_downgrade_job_evidence'")) == 0
                assert db.execute(text("SELECT relrowsecurity,relforcerowsecurity FROM pg_class WHERE oid='public.background_jobs'::regclass")).one() == (True, True)
                db.execute(text("SELECT set_config('app.current_organization_id',:org,true)"), {"org": str(org_id)})
                assert db.scalar(text("SELECT id FROM background_jobs WHERE id=:id"), {"id": job_id}) == job_id
        finally:
            with pg.engine.begin() as db:
                db.execute(text("TRUNCATE background_jobs CASCADE"))
                db.execute(text("DELETE FROM organizations WHERE id=:id"), {"id": org_id})
        migrate("downgrade", PARENT)
        migrate("upgrade", HEAD)


@pytest.mark.parametrize("owner", ["ap_employee_migration", "postgres"])
def test_route_bearing_refusal_both_owner_profiles(pg, work, owner):
    with topology(pg, owner):
        result = migrate("downgrade", PARENT, check=False)
        assert result.returncode != 0 and "INGRESS_DOWNGRADE_PROTECTED_EVIDENCE" in result.stderr
        with pg.engine.connect() as db:
            assert db.scalar(text("SELECT version_num FROM alembic_version")) == HEAD
            assert db.scalar(text("SELECT count(*) FROM email_intake_routes")) == 1


@pytest.mark.parametrize("owner", ["ap_employee_migration", "postgres"])
def test_exact_head_rls_contract_both_owner_profiles(pg, owner):
    from tests.test_postgresql_tenant_rls import test_live_role_is_not_superuser_or_bypassrls

    with topology(pg, owner):
        test_live_role_is_not_superuser_or_bypassrls(pg.engine, None)
