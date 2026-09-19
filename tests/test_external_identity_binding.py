from __future__ import annotations

import json
from uuid import uuid4

import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

import app.services.external_identity_binding as binding_module
from app.cli.bind_external_human_identity import main
from app.core.config import Settings
from app.domain.models import (
    AuditEvent,
    ExternalHumanIdentity,
    MembershipRoleAssignment,
    OrganizationMembership,
    Permission,
    Role,
    User,
)
from app.services.external_identity_binding import (
    ExternalIdentityBindingConflictError,
    ExternalIdentityBindingError,
    bind_external_human_identity,
)


ISSUER = "https://issuer.example.test"
SUBJECT = "Case-Sensitive-Subject"


def settings(*, environment: str = "testing") -> Settings:
    return Settings(
        _env_file=None,
        app_environment=environment,
        database_url=(
            "sqlite+pysqlite://" if environment == "testing"
            else "postgresql+psycopg://localhost/unused"
        ),
    )


def counts(db) -> dict[str, int]:
    models = [
        User,
        OrganizationMembership,
        Role,
        MembershipRoleAssignment,
        Permission,
    ]
    return {
        model.__tablename__: db.scalar(select(func.count()).select_from(model))
        for model in models
    }


def test_new_binding_is_exact_audited_and_has_no_authority_side_effects(
    api_context, seeded_tenant,
):
    with api_context.session_factory() as db:
        before = counts(db)
        result = bind_external_human_identity(
            db,
            settings(),
            user_id=seeded_tenant.user_one_id,
            issuer=ISSUER,
            subject=SUBJECT,
        )
        db.commit()

        assert result.created
        binding = db.get(ExternalHumanIdentity, result.identity_id)
        assert binding.user_id == seeded_tenant.user_one_id
        assert binding.issuer == ISSUER
        assert binding.subject == SUBJECT
        assert counts(db) == before

        event = db.scalar(select(AuditEvent))
        assert event.event_type == "identity.external_human_identity_bound"
        assert event.entity_type == "external_human_identity"
        assert event.entity_id == binding.id
        assert event.organization_id == seeded_tenant.organization_one_id
        assert event.actor_user_id is None
        assert event.event_metadata["target_user_id"] == str(seeded_tenant.user_one_id)
        assert event.event_metadata["issuer"] == ISSUER
        assert event.event_metadata["binding_created"] is True
        assert event.event_metadata["mechanism"] == "explicit_cli_command"
        fingerprint = event.event_metadata["subject_fingerprint_sha256"]
        assert len(fingerprint) == 64
        assert SUBJECT not in json.dumps(event.event_metadata)


def test_same_exact_binding_to_same_user_is_idempotent_without_duplicate_audit(
    api_context, seeded_tenant,
):
    arguments = {
        "user_id": seeded_tenant.user_one_id,
        "issuer": ISSUER,
        "subject": SUBJECT,
    }
    with api_context.session_factory() as db:
        first = bind_external_human_identity(db, settings(), **arguments)
        db.commit()
        second = bind_external_human_identity(db, settings(), **arguments)
        db.commit()

        assert first.created is True
        assert second.created is False
        assert second.identity_id == first.identity_id
        assert db.scalar(select(func.count()).select_from(ExternalHumanIdentity)) == 1
        assert db.scalar(select(func.count()).select_from(AuditEvent)) == 1


def test_existing_pair_for_different_user_hard_fails_without_partial_change(
    api_context, seeded_tenant,
):
    with api_context.session_factory() as db:
        db.add(ExternalHumanIdentity(
            user_id=seeded_tenant.user_two_id,
            issuer=ISSUER,
            subject=SUBJECT,
        ))
        db.commit()

        with pytest.raises(ExternalIdentityBindingConflictError):
            bind_external_human_identity(
                db,
                settings(),
                user_id=seeded_tenant.user_one_id,
                issuer=ISSUER,
                subject=SUBJECT,
            )
        assert db.scalar(select(func.count()).select_from(ExternalHumanIdentity)) == 1
        assert db.scalar(select(func.count()).select_from(AuditEvent)) == 0


def test_nonexistent_target_user_fails_without_mutation(api_context):
    with api_context.session_factory() as db:
        with pytest.raises(ExternalIdentityBindingError):
            bind_external_human_identity(
                db,
                settings(),
                user_id=uuid4(),
                issuer=ISSUER,
                subject=SUBJECT,
            )
        assert db.scalar(select(func.count()).select_from(ExternalHumanIdentity)) == 0
        assert db.scalar(select(func.count()).select_from(AuditEvent)) == 0


@pytest.mark.parametrize("issuer,subject", [
    ("", SUBJECT),
    ("   ", SUBJECT),
    (" https://issuer.example.test", SUBJECT),
    (ISSUER, ""),
    (ISSUER, "   "),
])
def test_blank_issuer_or_subject_fails_without_mutation(
    api_context, seeded_tenant, issuer, subject,
):
    with api_context.session_factory() as db:
        with pytest.raises(ExternalIdentityBindingError):
            bind_external_human_identity(
                db,
                settings(),
                user_id=seeded_tenant.user_one_id,
                issuer=issuer,
                subject=subject,
            )
        assert db.scalar(select(func.count()).select_from(ExternalHumanIdentity)) == 0
        assert db.scalar(select(func.count()).select_from(AuditEvent)) == 0


def test_subject_case_is_preserved_and_case_distinct(api_context, seeded_tenant):
    with api_context.session_factory() as db:
        first = bind_external_human_identity(
            db, settings(), user_id=seeded_tenant.user_one_id,
            issuer=ISSUER, subject="Subject-A",
        )
        second = bind_external_human_identity(
            db, settings(), user_id=seeded_tenant.user_one_id,
            issuer=ISSUER, subject="subject-a",
        )
        db.commit()
        assert first.identity_id != second.identity_id
        assert set(db.scalars(select(ExternalHumanIdentity.subject))) == {
            "Subject-A", "subject-a"
        }


def test_issuer_identifier_is_persisted_without_canonicalization(api_context, seeded_tenant):
    exact_issuer = "https://Issuer.Example.test/Tenant/"
    with api_context.session_factory() as db:
        result = bind_external_human_identity(
            db,
            settings(),
            user_id=seeded_tenant.user_one_id,
            issuer=exact_issuer,
            subject=SUBJECT,
        )
        db.commit()
        assert db.get(ExternalHumanIdentity, result.identity_id).issuer == exact_issuer


def test_non_https_issuer_is_rejected_outside_development(api_context, seeded_tenant):
    with api_context.session_factory() as db:
        with pytest.raises(ExternalIdentityBindingError):
            bind_external_human_identity(
                db,
                settings(environment="production"),
                user_id=seeded_tenant.user_one_id,
                issuer="http://issuer.example.test",
                subject=SUBJECT,
            )
        assert db.scalar(select(func.count()).select_from(ExternalHumanIdentity)) == 0


def test_audit_failure_rolls_back_the_binding_savepoint(
    api_context, seeded_tenant, monkeypatch,
):
    def fail_audit(*args, **kwargs):
        raise RuntimeError("audit unavailable")

    monkeypatch.setattr(binding_module, "record_audit_event", fail_audit)
    with api_context.session_factory() as db:
        with pytest.raises(RuntimeError):
            bind_external_human_identity(
                db,
                settings(),
                user_id=seeded_tenant.user_one_id,
                issuer=ISSUER,
                subject=SUBJECT,
            )
        assert db.scalar(select(func.count()).select_from(ExternalHumanIdentity)) == 0
        assert db.scalar(select(func.count()).select_from(AuditEvent)) == 0


def test_uniqueness_race_cannot_reassign_identity_or_write_partial_audit(
    api_context, seeded_tenant, monkeypatch,
):
    with api_context.session_factory() as db:
        winner = ExternalHumanIdentity(
            user_id=seeded_tenant.user_two_id,
            issuer=ISSUER,
            subject=SUBJECT,
        )
        db.add(winner)
        db.commit()

        real_existing = binding_module._existing_binding
        lookup_count = 0

        def hide_winner_once(session, *, issuer, subject):
            nonlocal lookup_count
            lookup_count += 1
            if lookup_count == 1:
                return None
            return real_existing(session, issuer=issuer, subject=subject)

        real_flush = db.flush
        race_injected = False

        def lose_insert_race(*args, **kwargs):
            nonlocal race_injected
            losing_binding_is_pending = any(
                isinstance(item, ExternalHumanIdentity)
                and item.user_id == seeded_tenant.user_one_id
                for item in db.new
            )
            if losing_binding_is_pending and not race_injected:
                race_injected = True
                raise IntegrityError("INSERT", {}, Exception("unique conflict"))
            return real_flush(*args, **kwargs)

        monkeypatch.setattr(binding_module, "_existing_binding", hide_winner_once)
        monkeypatch.setattr(db, "flush", lose_insert_race)
        with pytest.raises(ExternalIdentityBindingConflictError):
            bind_external_human_identity(
                db,
                settings(),
                user_id=seeded_tenant.user_one_id,
                issuer=ISSUER,
                subject=SUBJECT,
            )

        assert db.scalar(select(func.count()).select_from(ExternalHumanIdentity)) == 1
        assert db.get(ExternalHumanIdentity, winner.id).user_id == seeded_tenant.user_two_id
        assert db.scalar(select(func.count()).select_from(AuditEvent)) == 0


def test_cli_executes_explicit_transaction_without_echoing_subject(
    api_context, seeded_tenant, monkeypatch, capsys,
):
    monkeypatch.setattr("app.db.session.SessionLocal", api_context.session_factory)
    monkeypatch.setattr("app.core.config.get_settings", settings)
    monkeypatch.setattr("sys.argv", [
        "bind-external-identity",
        "--user-id", str(seeded_tenant.user_one_id),
        "--issuer", ISSUER,
        "--subject", SUBJECT,
    ])

    main()

    output = capsys.readouterr().out
    assert "binding created" in output.lower()
    assert SUBJECT not in output
    with api_context.session_factory() as db:
        binding = db.scalar(select(ExternalHumanIdentity))
        assert binding.user_id == seeded_tenant.user_one_id
        assert binding.issuer == ISSUER and binding.subject == SUBJECT
        assert db.scalar(select(func.count()).select_from(AuditEvent)) == 1


def test_cli_requires_all_explicit_identifiers(monkeypatch):
    monkeypatch.setattr("sys.argv", ["bind-external-identity"])
    with pytest.raises(SystemExit) as error:
        main()
    assert error.value.code == 2
