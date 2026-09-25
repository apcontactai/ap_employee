from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
from time import time
from uuid import uuid4

import pytest
from fastapi import Request, Response
from sqlalchemy import func, select

import app.api.identity as identity_module
import app.services.browser_session as browser_session_module
from app.api.identity import get_human_principal
from app.api.session_cookie import clear_browser_session_cookie, set_browser_session_cookie
from app.core.config import Settings, get_settings
from app.domain.enums import MembershipStatus
from app.domain.models import (
    AuditEvent,
    BrowserSession,
    ExternalHumanIdentity,
    MembershipRoleAssignment,
    OrganizationMembership,
    User,
    Vendor,
)
from app.domain.permissions import PermissionCode
from app.main import app
from app.security.oidc import VerifiedOidcIdentity
from app.services.browser_session import (
    BrowserSessionError,
    create_browser_session,
    digest_browser_session_token,
    revoke_browser_session,
)


ISSUER = "https://issuer.example.test"


def settings_for_test(*, environment: str = "testing", development_auth_enabled: bool = True):
    return Settings(
        _env_file=None,
        app_environment=environment,
        database_url=(
            "sqlite+pysqlite://" if environment == "testing"
            else "postgresql+psycopg://localhost/unused"
        ),
        development_auth_enabled=development_auth_enabled,
        oidc_issuer=ISSUER,
        oidc_audience="ap-api",
    )


def create_session(api_context, user_id, *, now=None):
    with api_context.session_factory() as db:
        created = create_browser_session(
            db, settings_for_test(), user_id=user_id, now=now,
        )
        db.commit()
    return created


def set_session_cookie(api_context, raw_token: str) -> None:
    api_context.client.cookies.set(
        "ap_browser_session", raw_token, path="/api/v1",
    )


def session_headers(seeded_tenant, *, csrf_token: str | None = None):
    headers = {"X-Organization-ID": str(seeded_tenant.organization_one_id)}
    if csrf_token is not None:
        headers["X-CSRF-Token"] = csrf_token
    return headers


def issue_csrf(api_context) -> str:
    response = api_context.client.get("/api/v1/auth/csrf")
    assert response.status_code == 200
    assert response.headers["Cache-Control"] == "no-store"
    return response.json()["csrf_token"]


def test_creation_requires_existing_user_without_authority_side_effects(api_context):
    with api_context.session_factory() as db:
        before_memberships = db.scalar(select(func.count()).select_from(OrganizationMembership))
        before_assignments = db.scalar(select(func.count()).select_from(MembershipRoleAssignment))
        with pytest.raises(BrowserSessionError):
            create_browser_session(db, settings_for_test(), user_id=uuid4())
        assert db.scalar(select(func.count()).select_from(BrowserSession)) == 0
        assert db.scalar(select(func.count()).select_from(OrganizationMembership)) == before_memberships
        assert db.scalar(select(func.count()).select_from(MembershipRoleAssignment)) == before_assignments


def test_creation_uses_distinct_high_entropy_tokens_and_persists_only_digest(
    api_context, seeded_tenant,
):
    first = create_session(api_context, seeded_tenant.user_one_id)
    second = create_session(api_context, seeded_tenant.user_one_id)

    assert first.raw_token and len(first.raw_token) >= 64
    assert second.raw_token and first.raw_token != second.raw_token
    assert first.raw_token not in repr(first)
    with api_context.session_factory() as db:
        records = list(db.scalars(select(BrowserSession).order_by(BrowserSession.created_at)))
        assert {record.token_digest for record in records} == {
            digest_browser_session_token(first.raw_token),
            digest_browser_session_token(second.raw_token),
        }
        assert all(record.token_digest not in {first.raw_token, second.raw_token} for record in records)


def test_creation_expiry_is_bounded_and_audit_contains_no_secret(
    api_context, seeded_tenant,
):
    now = datetime(2026, 1, 2, 3, 4, tzinfo=timezone.utc)
    created = create_session(api_context, seeded_tenant.user_one_id, now=now)
    assert created.expires_at == now + timedelta(hours=8)

    with api_context.session_factory() as db:
        record = db.get(BrowserSession, created.session_id)
        event = db.scalar(select(AuditEvent).where(
            AuditEvent.event_type == "authentication.browser_session_created"
        ))
        assert record.created_at.replace(tzinfo=timezone.utc) == now
        assert record.expires_at.replace(tzinfo=timezone.utc) == created.expires_at
        assert event.actor_user_id == seeded_tenant.user_one_id
        assert event.entity_id == created.session_id
        evidence = json.dumps(event.event_metadata)
        assert created.raw_token not in evidence
        assert record.token_digest not in evidence
        assert "csrf" not in evidence.lower()


def test_creation_audit_failure_rolls_back_session(
    api_context, seeded_tenant, monkeypatch,
):
    def fail_audit(*args, **kwargs):
        raise RuntimeError("audit unavailable")

    monkeypatch.setattr(
        browser_session_module,
        "record_audit_event",
        fail_audit,
    )
    with api_context.session_factory() as db:
        with pytest.raises(RuntimeError, match="audit unavailable"):
            create_browser_session(
                db, settings_for_test(), user_id=seeded_tenant.user_one_id,
            )
        assert db.scalar(select(func.count()).select_from(BrowserSession)) == 0


def test_valid_cookie_authenticates_correct_existing_user(api_context, seeded_tenant):
    created = create_session(api_context, seeded_tenant.user_one_id)
    set_session_cookie(api_context, created.raw_token)
    response = api_context.client.get("/api/v1/me")
    assert response.status_code == 200
    assert response.json()["user_id"] == str(seeded_tenant.user_one_id)


@pytest.mark.parametrize("state", ["unknown", "expired", "revoked"])
def test_unknown_expired_and_revoked_cookie_sessions_are_unauthorized(
    api_context, seeded_tenant, state,
):
    if state == "unknown":
        raw_token = "unknown-session-token-with-no-database-record"
    else:
        created = create_session(api_context, seeded_tenant.user_one_id)
        raw_token = created.raw_token
        with api_context.session_factory.begin() as db:
            record = db.get(BrowserSession, created.session_id)
            if state == "expired":
                current = datetime.now(timezone.utc)
                record.created_at = current - timedelta(hours=2)
                record.expires_at = current - timedelta(hours=1)
            else:
                record.revoked_at = datetime.now(timezone.utc)
    set_session_cookie(api_context, raw_token)
    response = api_context.client.get("/api/v1/me")
    assert response.status_code == 401
    assert raw_token not in response.text


def test_session_with_unavailable_user_fails_closed(api_context):
    raw_token = "synthetic-corrupt-session-token"
    now = datetime.now(timezone.utc)
    with api_context.session_factory() as db:
        db.connection().exec_driver_sql("PRAGMA foreign_keys=OFF")
        db.add(BrowserSession(
            user_id=uuid4(),
            token_digest=digest_browser_session_token(raw_token),
            created_at=now,
            expires_at=now + timedelta(hours=1),
        ))
        db.commit()
        db.connection().exec_driver_sql("PRAGMA foreign_keys=ON")
        db.commit()
    set_session_cookie(api_context, raw_token)
    assert api_context.client.get("/api/v1/me").status_code == 401


def test_session_does_not_create_or_grant_membership(api_context, seeded_tenant):
    with api_context.session_factory.begin() as db:
        user = User(
            organization_id=seeded_tenant.organization_one_id,
            email="session-only@example.test",
        )
        db.add(user)
        db.flush()
        user_id = user.id
    created = create_session(api_context, user_id)
    set_session_cookie(api_context, created.raw_token)

    me = api_context.client.get("/api/v1/me")
    denied = api_context.client.get(
        f"/api/v1/organizations/{seeded_tenant.organization_one_id}/vendors",
        headers={"X-Organization-ID": str(seeded_tenant.organization_one_id)},
    )
    assert me.status_code == 200 and me.json()["memberships"] == []
    assert denied.status_code == 403


def test_membership_and_rbac_changes_take_effect_without_new_session(
    api_context, seeded_tenant, grant_permissions,
):
    assignment_id = grant_permissions(
        seeded_tenant.user_one_id,
        seeded_tenant.organization_one_id,
        PermissionCode.VENDOR_READ,
    )
    created = create_session(api_context, seeded_tenant.user_one_id)
    set_session_cookie(api_context, created.raw_token)
    url = f"/api/v1/organizations/{seeded_tenant.organization_one_id}/vendors"
    headers = session_headers(seeded_tenant)
    assert api_context.client.get(url, headers=headers).status_code == 200

    with api_context.session_factory.begin() as db:
        db.delete(db.get(MembershipRoleAssignment, assignment_id))
    assert api_context.client.get(url, headers=headers).status_code == 403

    grant_permissions(
        seeded_tenant.user_one_id,
        seeded_tenant.organization_one_id,
        PermissionCode.VENDOR_READ,
    )
    with api_context.session_factory.begin() as db:
        membership = db.scalar(select(OrganizationMembership).where(
            OrganizationMembership.user_id == seeded_tenant.user_one_id,
            OrganizationMembership.organization_id == seeded_tenant.organization_one_id,
        ))
        membership.status = MembershipStatus.INACTIVE
    assert api_context.client.get(url, headers=headers).status_code == 403


@pytest.mark.parametrize("other", ["bearer", "development"])
def test_cookie_cannot_be_combined_with_other_human_credentials(
    api_context, seeded_tenant, other,
):
    created = create_session(api_context, seeded_tenant.user_one_id)
    set_session_cookie(api_context, created.raw_token)
    headers = {}
    if other == "bearer":
        headers["Authorization"] = "Bearer unrelated"
    else:
        headers["X-User-ID"] = str(seeded_tenant.user_two_id)
    response = api_context.client.get("/api/v1/me", headers=headers)
    assert response.status_code == 400


def test_bearer_and_development_header_remain_fail_closed(api_context, seeded_tenant):
    response = api_context.client.get("/api/v1/me", headers={
        "Authorization": "Bearer unrelated",
        "X-User-ID": str(seeded_tenant.user_one_id),
    })
    assert response.status_code == 400


def test_development_authentication_remains_gated_and_usable(api_context, seeded_tenant):
    assert api_context.client.get(
        "/api/v1/me", headers={"X-User-ID": str(seeded_tenant.user_one_id)},
    ).status_code == 200
    app.dependency_overrides[get_settings] = lambda: settings_for_test(
        development_auth_enabled=False
    )
    assert api_context.client.get(
        "/api/v1/me", headers={"X-User-ID": str(seeded_tenant.user_one_id)},
    ).status_code == 400


def test_cookie_flags_are_centralized_and_secure_outside_local_environments():
    production = settings_for_test(environment="production")
    response = Response()
    set_browser_session_cookie(response, raw_token="opaque", settings=production)
    header = response.headers["set-cookie"].lower()
    assert "httponly" in header
    assert "secure" in header
    assert "samesite=lax" in header
    assert "path=/api/v1" in header
    assert "max-age=28800" in header
    assert "opaque" in header

    testing_response = Response()
    set_browser_session_cookie(testing_response, raw_token="opaque", settings=settings_for_test())
    assert "secure" not in testing_response.headers["set-cookie"].lower()


def test_cookie_authenticated_unsafe_request_requires_correct_csrf(
    api_context, seeded_tenant, grant_permissions,
):
    grant_permissions(
        seeded_tenant.user_one_id,
        seeded_tenant.organization_one_id,
        PermissionCode.VENDOR_CREATE,
    )
    created = create_session(api_context, seeded_tenant.user_one_id)
    set_session_cookie(api_context, created.raw_token)
    url = f"/api/v1/organizations/{seeded_tenant.organization_one_id}/vendors"
    payload = {"name": "CSRF protected vendor"}

    missing = api_context.client.post(
        url, headers=session_headers(seeded_tenant), json=payload,
    )
    wrong = api_context.client.post(
        url, headers=session_headers(seeded_tenant, csrf_token="wrong"), json=payload,
    )
    csrf_token = issue_csrf(api_context)
    accepted = api_context.client.post(
        url, headers=session_headers(seeded_tenant, csrf_token=csrf_token), json=payload,
    )
    assert missing.status_code == 403 and missing.json()["detail"] == "CSRF validation failed."
    assert wrong.status_code == 403 and wrong.json()["detail"] == "CSRF validation failed."
    assert accepted.status_code == 201
    with api_context.session_factory() as db:
        assert db.scalar(select(func.count()).select_from(Vendor)) == 1


def test_safe_cookie_get_does_not_require_csrf(api_context, seeded_tenant):
    created = create_session(api_context, seeded_tenant.user_one_id)
    set_session_cookie(api_context, created.raw_token)
    assert api_context.client.get("/api/v1/me").status_code == 200


def test_safe_head_authentication_does_not_require_csrf(api_context, seeded_tenant):
    created = create_session(api_context, seeded_tenant.user_one_id)
    request = Request({
        "type": "http",
        "http_version": "1.1",
        "method": "HEAD",
        "scheme": "http",
        "path": "/api/v1/me",
        "raw_path": b"/api/v1/me",
        "query_string": b"",
        "headers": [(b"cookie", f"ap_browser_session={created.raw_token}".encode())],
        "client": ("testclient", 50000),
        "server": ("testserver", 80),
    })
    with api_context.session_factory() as db:
        principal = get_human_principal(
            request=request,
            credentials=None,
            x_user_id=None,
            settings=settings_for_test(),
            db=db,
        )
    assert principal.user_id == seeded_tenant.user_one_id


def test_csrf_and_session_tokens_cannot_substitute_for_each_other(
    api_context, seeded_tenant,
):
    created = create_session(api_context, seeded_tenant.user_one_id)
    set_session_cookie(api_context, created.raw_token)
    csrf_token = issue_csrf(api_context)

    session_as_csrf = api_context.client.post(
        "/api/v1/auth/logout", headers={"X-CSRF-Token": created.raw_token},
    )
    assert session_as_csrf.status_code == 403

    api_context.client.cookies.clear()
    set_session_cookie(api_context, csrf_token)
    csrf_as_session = api_context.client.get("/api/v1/me")
    assert csrf_as_session.status_code == 401


class StaticVerifiedOidcToken:
    def verify(self, _: str) -> VerifiedOidcIdentity:
        return VerifiedOidcIdentity(
            issuer=ISSUER,
            subject="human-one",
            expires_at=int(time()) + 300,
        )


def test_bearer_unsafe_request_does_not_require_browser_csrf(
    api_context, seeded_tenant, grant_permissions, monkeypatch,
):
    app.dependency_overrides[get_settings] = lambda: settings_for_test(
        development_auth_enabled=False
    )
    monkeypatch.setattr(
        identity_module, "get_oidc_token_verifier", lambda _: StaticVerifiedOidcToken()
    )
    with api_context.session_factory.begin() as db:
        db.add(ExternalHumanIdentity(
            user_id=seeded_tenant.user_one_id,
            issuer=ISSUER,
            subject="human-one",
        ))
    grant_permissions(
        seeded_tenant.user_one_id,
        seeded_tenant.organization_one_id,
        PermissionCode.VENDOR_CREATE,
    )
    response = api_context.client.post(
        f"/api/v1/organizations/{seeded_tenant.organization_one_id}/vendors",
        headers={
            "Authorization": "Bearer signed-test-token",
            "X-Organization-ID": str(seeded_tenant.organization_one_id),
        },
        json={"name": "Bearer vendor"},
    )
    assert response.status_code == 201


def test_logout_revokes_exact_session_clears_cookie_and_is_idempotent(
    api_context, seeded_tenant,
):
    target = create_session(api_context, seeded_tenant.user_one_id)
    unrelated = create_session(api_context, seeded_tenant.user_one_id)
    set_session_cookie(api_context, target.raw_token)
    csrf_token = issue_csrf(api_context)

    response = api_context.client.post(
        "/api/v1/auth/logout", headers={"X-CSRF-Token": csrf_token},
    )
    assert response.status_code == 204
    clear_header = response.headers["set-cookie"].lower()
    assert 'ap_browser_session="";' in clear_header
    assert "max-age=0" in clear_header
    assert "httponly" in clear_header
    assert "samesite=lax" in clear_header
    assert "path=/api/v1" in clear_header

    with api_context.session_factory() as db:
        assert db.get(BrowserSession, target.session_id).revoked_at is not None
        assert db.get(BrowserSession, unrelated.session_id).revoked_at is None
    assert api_context.client.post("/api/v1/auth/logout").status_code == 204
    with api_context.session_factory() as db:
        assert db.scalar(select(func.count()).select_from(AuditEvent).where(
            AuditEvent.event_type == "authentication.browser_session_revoked"
        )) == 1


def test_invalid_or_expired_logout_safely_clears_cookie(api_context):
    set_session_cookie(api_context, "invalid-session")
    response = api_context.client.post("/api/v1/auth/logout")
    assert response.status_code == 204
    assert "max-age=0" in response.headers["set-cookie"].lower()


def test_bearer_cannot_revoke_an_unrelated_cookie_session(
    api_context, seeded_tenant,
):
    created = create_session(api_context, seeded_tenant.user_one_id)
    set_session_cookie(api_context, created.raw_token)
    ambiguous = api_context.client.post(
        "/api/v1/auth/logout", headers={"Authorization": "Bearer unrelated"},
    )
    assert ambiguous.status_code == 400
    with api_context.session_factory() as db:
        assert db.get(BrowserSession, created.session_id).revoked_at is None

    api_context.client.cookies.clear()
    bearer_only = api_context.client.post(
        "/api/v1/auth/logout", headers={"Authorization": "Bearer unrelated"},
    )
    assert bearer_only.status_code == 204
    with api_context.session_factory() as db:
        assert db.get(BrowserSession, created.session_id).revoked_at is None


def test_logout_audit_contains_no_session_or_csrf_secret(api_context, seeded_tenant):
    created = create_session(api_context, seeded_tenant.user_one_id)
    set_session_cookie(api_context, created.raw_token)
    csrf_token = issue_csrf(api_context)
    response = api_context.client.post(
        "/api/v1/auth/logout", headers={"X-CSRF-Token": csrf_token},
    )
    assert response.status_code == 204

    with api_context.session_factory() as db:
        event = db.scalar(select(AuditEvent).where(
            AuditEvent.event_type == "authentication.browser_session_revoked"
        ))
        evidence = json.dumps(event.event_metadata)
        assert event.actor_user_id == seeded_tenant.user_one_id
        assert event.entity_id == created.session_id
        assert created.raw_token not in evidence
        assert csrf_token not in evidence
        assert "digest" not in evidence.lower()


def test_revocation_audit_failure_rolls_back_revocation(
    api_context, seeded_tenant, monkeypatch,
):
    created = create_session(api_context, seeded_tenant.user_one_id)

    def fail_audit(*args, **kwargs):
        raise RuntimeError("audit unavailable")

    monkeypatch.setattr(
        browser_session_module,
        "record_audit_event",
        fail_audit,
    )
    with api_context.session_factory() as db:
        browser_session = db.get(BrowserSession, created.session_id)
        with pytest.raises(RuntimeError, match="audit unavailable"):
            revoke_browser_session(db, browser_session)
        db.expire_all()
        assert db.get(BrowserSession, created.session_id).revoked_at is None
        assert db.scalar(select(func.count()).select_from(AuditEvent).where(
            AuditEvent.event_type == "authentication.browser_session_revoked"
        )) == 0


def test_cookie_clear_helper_uses_same_security_scope():
    response = Response()
    clear_browser_session_cookie(response, settings=settings_for_test(environment="production"))
    header = response.headers["set-cookie"].lower()
    assert "secure" in header
    assert "httponly" in header
    assert "samesite=lax" in header
    assert "path=/api/v1" in header

def test_development_browser_login_creates_normal_session(
    api_context, seeded_tenant,
):
    settings = settings_for_test(environment="development")
    settings.development_browser_user_id = seeded_tenant.user_one_id
    app.dependency_overrides[get_settings] = lambda: settings

    response = api_context.client.post(
        "/api/v1/auth/development-login",
        follow_redirects=False,
    )

    assert response.status_code == 204, response.text
    assert "ap_browser_session" in response.cookies

    me = api_context.client.get("/api/v1/me")
    assert me.status_code == 200
    assert me.json()["user_id"] == str(seeded_tenant.user_one_id)


@pytest.mark.parametrize("environment", ["testing", "staging", "production"])
def test_development_browser_login_is_unavailable_outside_development(
    api_context, seeded_tenant, environment,
):
    settings = settings_for_test(environment=environment)
    settings.development_browser_user_id = seeded_tenant.user_one_id
    app.dependency_overrides[get_settings] = lambda: settings

    response = api_context.client.post("/api/v1/auth/development-login")

    assert response.status_code == 404
    assert "ap_browser_session" not in response.cookies


def test_development_browser_login_requires_explicit_auth_gate(
    api_context, seeded_tenant,
):
    settings = settings_for_test(
        environment="development",
        development_auth_enabled=False,
    )
    settings.development_browser_user_id = seeded_tenant.user_one_id
    app.dependency_overrides[get_settings] = lambda: settings

    response = api_context.client.post("/api/v1/auth/development-login")

    assert response.status_code == 404
    assert "ap_browser_session" not in response.cookies


def test_development_browser_login_requires_configured_user(api_context):
    settings = settings_for_test(environment="development")
    settings.development_browser_user_id = None
    app.dependency_overrides[get_settings] = lambda: settings

    response = api_context.client.post("/api/v1/auth/development-login")

    assert response.status_code == 503
    assert "ap_browser_session" not in response.cookies


def test_development_browser_login_rejects_unknown_user(
    api_context,
):
    settings = settings_for_test(environment="development")
    settings.development_browser_user_id = uuid4()
    app.dependency_overrides[get_settings] = lambda: settings

    response = api_context.client.post("/api/v1/auth/development-login")

    assert response.status_code == 503
    assert "ap_browser_session" not in response.cookies
