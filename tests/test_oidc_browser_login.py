from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
from pathlib import Path
import secrets
from threading import Barrier
from time import time
from urllib.parse import parse_qs, urlencode, urlsplit

from cryptography.fernet import Fernet
from cryptography.hazmat.primitives.asymmetric import rsa
import httpx
import jwt
import pytest
from pydantic import SecretStr, ValidationError
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import sessionmaker

import app.api.routers.auth as auth_module
from app.core.config import Settings, get_settings
from app.domain.models import (
    AuditEvent,
    BrowserSession,
    ExternalHumanIdentity,
    MembershipRoleAssignment,
    OidcLoginTransaction,
    OrganizationMembership,
    Role,
    User,
)
from app.main import app
from app.security.oidc_browser import (
    OidcBrowserClient,
    OidcBrowserClientConfiguration,
)
from app.services.browser_session import BrowserSessionError
from app.services.oidc_login import (
    OidcLoginTransactionError,
    consume_oidc_login_transaction,
    create_oidc_login_transaction,
)


ISSUER = "https://issuer.example.test"
CLIENT_ID = "browser-client"
CLIENT_SECRET = "test-client-secret"
REDIRECT_URI = "http://testserver/api/v1/auth/callback"
FRONTEND_ORIGIN = "http://frontend.test"


@dataclass(frozen=True)
class SigningKey:
    kid: str
    private_key: object
    jwk: dict[str, object]


@pytest.fixture(scope="session")
def browser_signing_keys() -> tuple[SigningKey, SigningKey]:
    def create(kid: str) -> SigningKey:
        private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        jwk = jwt.algorithms.RSAAlgorithm.to_jwk(
            private_key.public_key(), as_dict=True
        )
        jwk.update({"kid": kid, "use": "sig", "alg": "RS256"})
        return SigningKey(kid, private_key, jwk)

    return create("trusted-key"), create("attacker-key")


def id_token_for(
    signing_key: SigningKey,
    *,
    nonce: str,
    subject: str = "human-one",
    issuer: str = ISSUER,
    audience: object = CLIENT_ID,
    kid: str | None = None,
    claims: dict[str, object] | None = None,
    omit: tuple[str, ...] = (),
) -> str:
    now = int(time())
    payload: dict[str, object] = {
        "iss": issuer,
        "sub": subject,
        "aud": audience,
        "iat": now,
        "exp": now + 300,
        "nonce": nonce,
    }
    if claims:
        payload.update(claims)
    for claim in omit:
        payload.pop(claim, None)
    return jwt.encode(
        payload,
        signing_key.private_key,
        algorithm="RS256",
        headers={"kid": kid or signing_key.kid},
    )


@dataclass
class MockBrowserProvider:
    signing_key: SigningKey
    discovery_unavailable: bool = False
    token_unavailable: bool = False
    token_status: int = 200
    malformed_json: bool = False
    token_payload: dict[str, object] | None = None
    pkce_methods: list[str] = field(default_factory=lambda: ["S256"])
    discovery_calls: int = 0
    token_calls: int = 0
    jwks_calls: int = 0
    token_requests: list[dict[str, list[str]]] = field(default_factory=list)
    authorization_header: str | None = None

    def __post_init__(self) -> None:
        self.discovery_url = ISSUER + "/.well-known/openid-configuration"
        self.authorization_endpoint = ISSUER + "/authorize"
        self.token_endpoint = ISSUER + "/token"
        self.jwks_url = ISSUER + "/jwks"
        self.http_client = httpx.Client(
            transport=httpx.MockTransport(self._handle), follow_redirects=False
        )

    def _handle(self, request: httpx.Request) -> httpx.Response:
        if str(request.url) == self.discovery_url:
            self.discovery_calls += 1
            if self.discovery_unavailable:
                raise httpx.ConnectError("discovery unavailable", request=request)
            return httpx.Response(200, json={
                "issuer": ISSUER,
                "authorization_endpoint": self.authorization_endpoint,
                "token_endpoint": self.token_endpoint,
                "jwks_uri": self.jwks_url,
                "response_types_supported": ["code"],
                "grant_types_supported": ["authorization_code"],
                "code_challenge_methods_supported": self.pkce_methods,
                "token_endpoint_auth_methods_supported": ["client_secret_basic"],
            })
        if str(request.url) == self.jwks_url:
            self.jwks_calls += 1
            return httpx.Response(200, json={"keys": [self.signing_key.jwk]})
        if str(request.url) == self.token_endpoint:
            self.token_calls += 1
            self.authorization_header = request.headers.get("Authorization")
            self.token_requests.append(parse_qs(request.content.decode("ascii")))
            if self.token_unavailable:
                raise httpx.ConnectError("token endpoint unavailable", request=request)
            if self.token_status != 200:
                return httpx.Response(self.token_status, json={"error": "invalid_grant"})
            if self.malformed_json:
                return httpx.Response(200, content=b"not-json")
            return httpx.Response(200, json=self.token_payload or {})
        return httpx.Response(404)

    def client(self, settings: Settings) -> OidcBrowserClient:
        return OidcBrowserClient(
            OidcBrowserClientConfiguration(
                issuer=ISSUER,
                client_id=CLIENT_ID,
                client_secret=SecretStr(CLIENT_SECRET),
                discovery_url=self.discovery_url,
                allowed_algorithms=("RS256",),
                clock_skew_seconds=0,
                http_timeout_seconds=0.25,
                jwks_cache_seconds=300,
                require_https=False,
            ),
            http_client=self.http_client,
        )


def browser_settings(**overrides) -> Settings:
    values = {
        "_env_file": None,
        "app_environment": "testing",
        "database_url": "sqlite+pysqlite://",
        "development_auth_enabled": False,
        "oidc_issuer": ISSUER,
        "oidc_audience": "ap-api",
        "oidc_discovery_url": ISSUER + "/.well-known/openid-configuration",
        "oidc_client_id": CLIENT_ID,
        "oidc_client_secret": SecretStr(CLIENT_SECRET),
        "oidc_redirect_uri": REDIRECT_URI,
        "oidc_login_transaction_key": SecretStr(Fernet.generate_key().decode("ascii")),
        "oidc_login_transaction_lifetime_seconds": 300,
        "browser_frontend_origin": FRONTEND_ORIGIN,
        "browser_post_login_path": "/",
        "oidc_clock_skew_seconds": 0,
    }
    values.update(overrides)
    return Settings(**values)


def configure_flow(api_context, monkeypatch, provider: MockBrowserProvider) -> Settings:
    settings = browser_settings()
    client = provider.client(settings)
    app.dependency_overrides[get_settings] = lambda: settings
    monkeypatch.setattr(auth_module, "get_oidc_browser_client", lambda _: client)
    return settings


def start_login(api_context, *, return_to: str | None = None):
    params = {"return_to": return_to} if return_to is not None else None
    response = api_context.client.get(
        "/api/v1/auth/login", params=params, follow_redirects=False
    )
    query = parse_qs(urlsplit(response.headers.get("location", "")).query)
    return response, query


def bind_identity(api_context, user_id, *, issuer=ISSUER, subject="human-one"):
    with api_context.session_factory.begin() as db:
        db.add(ExternalHumanIdentity(
            user_id=user_id, issuer=issuer, subject=subject,
        ))


def callback(api_context, *, state: str, code: str = "authorization-code"):
    return api_context.client.get(
        "/api/v1/auth/callback?" + urlencode({"state": state, "code": code}),
        follow_redirects=False,
    )


def session_cookie_issued(response) -> bool:
    return any(
        header.lower().startswith("ap_browser_session=")
        for header in response.headers.get_list("set-cookie")
    )


def test_login_initiation_uses_minimal_oidc_code_pkce_request_and_safe_storage(
    api_context, monkeypatch, browser_signing_keys,
):
    provider = MockBrowserProvider(browser_signing_keys[0])
    configure_flow(api_context, monkeypatch, provider)
    response, query = start_login(api_context, return_to="/invoices?view=open")

    assert response.status_code == 302
    assert urlsplit(response.headers["location"]).path == "/authorize"
    assert set(query) == {
        "response_type", "client_id", "redirect_uri", "scope", "state",
        "nonce", "code_challenge", "code_challenge_method",
    }
    assert query["response_type"] == ["code"]
    assert query["client_id"] == [CLIENT_ID]
    assert query["redirect_uri"] == [REDIRECT_URI]
    assert query["scope"] == ["openid"]
    assert query["code_challenge_method"] == ["S256"]
    assert len(query["state"][0]) >= 43
    assert len(query["nonce"][0]) >= 43
    assert "httponly" in response.headers["set-cookie"].lower()
    assert "path=/api/v1/auth/callback" in response.headers["set-cookie"].lower()
    assert "samesite=lax" in response.headers["set-cookie"].lower()
    assert response.headers["Cache-Control"] == "no-store"
    correlation_token = api_context.client.cookies.get("ap_oidc_login")

    with api_context.session_factory() as db:
        transaction = db.scalar(select(OidcLoginTransaction))
        assert transaction is not None
        assert transaction.return_path == "/invoices?view=open"
        assert transaction.state_digest != query["state"][0]
        assert transaction.browser_correlation_digest != correlation_token
        assert transaction.nonce_digest != query["nonce"][0]
        assert query["state"][0] not in transaction.pkce_verifier_ciphertext
        assert query["nonce"][0] not in transaction.pkce_verifier_ciphertext
        assert transaction.consumed_at is None
        assert (
            transaction.expires_at.replace(tzinfo=timezone.utc)
            - transaction.created_at.replace(tzinfo=timezone.utc)
        ) == timedelta(minutes=5)


def test_successful_callback_verifies_pkce_nonce_binding_and_issues_session(
    api_context, seeded_tenant, monkeypatch, browser_signing_keys,
):
    provider = MockBrowserProvider(browser_signing_keys[0])
    configure_flow(api_context, monkeypatch, provider)
    bind_identity(api_context, seeded_tenant.user_one_id)
    login_response, query = start_login(api_context, return_to="/invoices")
    state, nonce, challenge = (
        query["state"][0], query["nonce"][0], query["code_challenge"][0]
    )
    id_token = id_token_for(browser_signing_keys[0], nonce=nonce)
    provider.token_payload = {
        "access_token": "provider-access-secret",
        "refresh_token": "provider-refresh-secret",
        "token_type": "Bearer",
        "id_token": id_token,
    }

    response = callback(api_context, state=state)

    assert response.status_code == 303
    assert response.headers["location"] == FRONTEND_ORIGIN + "/invoices"
    assert session_cookie_issued(response)
    assert "httponly" in response.headers.get_list("set-cookie")[0].lower()
    assert response.headers["Referrer-Policy"] == "no-referrer"
    assert provider.token_calls == 1 and provider.jwks_calls == 1
    token_request = provider.token_requests[0]
    verifier = token_request["code_verifier"][0]
    computed_challenge = jwt.utils.base64url_encode(
        sha256(verifier.encode("ascii")).digest()
    ).decode("ascii")
    assert computed_challenge == challenge
    assert token_request["code"] == ["authorization-code"]
    assert token_request["redirect_uri"] == [REDIRECT_URI]
    assert provider.authorization_header is not None
    assert CLIENT_SECRET not in response.text
    assert verifier not in login_response.headers["location"]

    with api_context.session_factory() as db:
        transaction = db.scalar(select(OidcLoginTransaction))
        browser_session = db.scalar(select(BrowserSession))
        event = db.scalar(select(AuditEvent).where(
            AuditEvent.event_type == "authentication.browser_session_created"
        ))
        assert transaction.consumed_at is not None
        assert verifier not in transaction.pkce_verifier_ciphertext
        assert browser_session.user_id == seeded_tenant.user_one_id
        assert event.event_metadata["mechanism"] == "oidc_authorization_code_pkce"
        evidence = json.dumps(event.event_metadata)
        for secret_value in (
            state, nonce, verifier, "authorization-code", "provider-access-secret",
            "provider-refresh-secret", id_token, "human-one",
        ):
            assert secret_value not in evidence

    me = api_context.client.get("/api/v1/me")
    assert me.status_code == 200
    assert me.json()["user_id"] == str(seeded_tenant.user_one_id)


def test_exact_issuer_subject_binding_is_required(
    api_context, seeded_tenant, monkeypatch, browser_signing_keys,
):
    provider = MockBrowserProvider(browser_signing_keys[0])
    configure_flow(api_context, monkeypatch, provider)
    bind_identity(
        api_context, seeded_tenant.user_one_id,
        issuer="https://different-issuer.example.test", subject="human-one",
    )
    _, query = start_login(api_context)
    provider.token_payload = {
        "id_token": id_token_for(
            browser_signing_keys[0], nonce=query["nonce"][0], subject="human-one"
        )
    }
    response = callback(api_context, state=query["state"][0])
    assert response.status_code == 403
    assert not session_cookie_issued(response)
    with api_context.session_factory() as db:
        assert db.scalar(select(func.count()).select_from(BrowserSession)) == 0


def test_email_and_authority_claims_never_jit_link_or_grant(
    api_context, seeded_tenant, monkeypatch, browser_signing_keys,
):
    provider = MockBrowserProvider(browser_signing_keys[0])
    configure_flow(api_context, monkeypatch, provider)
    _, query = start_login(api_context)
    with api_context.session_factory() as db:
        before = {
            model.__tablename__: db.scalar(select(func.count()).select_from(model))
            for model in (User, OrganizationMembership, Role, MembershipRoleAssignment)
        }
    provider.token_payload = {"id_token": id_token_for(
        browser_signing_keys[0],
        nonce=query["nonce"][0],
        subject="unbound-subject",
        claims={
            "email": "one@example.test",
            "name": "One",
            "roles": ["admin"],
            "groups": ["finance"],
            "organization_id": str(seeded_tenant.organization_one_id),
        },
    )}
    response = callback(api_context, state=query["state"][0])
    assert response.status_code == 403
    assert "unbound-subject" not in response.text
    assert not session_cookie_issued(response)
    with api_context.session_factory() as db:
        after = {
            model.__tablename__: db.scalar(select(func.count()).select_from(model))
            for model in (User, OrganizationMembership, Role, MembershipRoleAssignment)
        }
        assert after == before


def test_missing_unknown_and_browser_mismatched_state_fail_closed(
    api_context, monkeypatch, browser_signing_keys,
):
    provider = MockBrowserProvider(browser_signing_keys[0])
    configure_flow(api_context, monkeypatch, provider)
    _, query = start_login(api_context)

    missing = api_context.client.get(
        "/api/v1/auth/callback?code=secret-code", follow_redirects=False
    )
    assert missing.status_code == 400 and "secret-code" not in missing.text
    assert not session_cookie_issued(missing)

    api_context.client.cookies.set(
        "ap_oidc_login", secrets.token_urlsafe(32), path="/api/v1/auth/callback"
    )
    mismatch = callback(api_context, state=query["state"][0])
    assert mismatch.status_code == 400

    api_context.client.cookies.set(
        "ap_oidc_login", secrets.token_urlsafe(32), path="/api/v1/auth/callback"
    )
    unknown = callback(api_context, state=secrets.token_urlsafe(32))
    assert unknown.status_code == 400
    assert provider.token_calls == 0


def test_expired_state_is_consumed_never_exchanged_and_issues_no_cookie(
    api_context, monkeypatch, browser_signing_keys,
):
    provider = MockBrowserProvider(browser_signing_keys[0])
    configure_flow(api_context, monkeypatch, provider)
    _, query = start_login(api_context)
    current = datetime.now(timezone.utc)
    with api_context.session_factory.begin() as db:
        transaction = db.scalar(select(OidcLoginTransaction))
        transaction.created_at = current - timedelta(minutes=10)
        transaction.expires_at = current - timedelta(minutes=5)
    response = callback(api_context, state=query["state"][0])
    assert response.status_code == 400
    assert provider.token_calls == 0
    assert not session_cookie_issued(response)


def test_callback_replay_cannot_exchange_again_or_create_second_session(
    api_context, seeded_tenant, monkeypatch, browser_signing_keys,
):
    provider = MockBrowserProvider(browser_signing_keys[0])
    configure_flow(api_context, monkeypatch, provider)
    bind_identity(api_context, seeded_tenant.user_one_id)
    _, query = start_login(api_context)
    correlation = api_context.client.cookies.get("ap_oidc_login")
    provider.token_payload = {
        "id_token": id_token_for(browser_signing_keys[0], nonce=query["nonce"][0])
    }
    first = callback(api_context, state=query["state"][0])
    assert first.status_code == 303

    api_context.client.cookies.set(
        "ap_oidc_login", correlation, path="/api/v1/auth/callback"
    )
    replay = callback(api_context, state=query["state"][0])
    assert replay.status_code == 400
    assert provider.token_calls == 1
    with api_context.session_factory() as db:
        assert db.scalar(select(func.count()).select_from(BrowserSession)) == 1


def test_nonce_mismatch_fails_after_crypto_without_session(
    api_context, seeded_tenant, monkeypatch, browser_signing_keys,
):
    provider = MockBrowserProvider(browser_signing_keys[0])
    configure_flow(api_context, monkeypatch, provider)
    bind_identity(api_context, seeded_tenant.user_one_id)
    _, query = start_login(api_context)
    provider.token_payload = {
        "id_token": id_token_for(
            browser_signing_keys[0], nonce=secrets.token_urlsafe(32)
        )
    }
    response = callback(api_context, state=query["state"][0])
    assert response.status_code == 401
    assert not session_cookie_issued(response)


@pytest.mark.parametrize("failure", ["issuer", "audience", "signature"])
def test_wrong_id_token_issuer_audience_or_signature_is_rejected(
    api_context, seeded_tenant, monkeypatch, browser_signing_keys, failure,
):
    trusted, attacker = browser_signing_keys
    provider = MockBrowserProvider(trusted)
    configure_flow(api_context, monkeypatch, provider)
    bind_identity(api_context, seeded_tenant.user_one_id)
    _, query = start_login(api_context)
    arguments = {"nonce": query["nonce"][0]}
    if failure == "issuer":
        arguments["issuer"] = "https://wrong-issuer.example.test"
    elif failure == "audience":
        arguments["audience"] = "wrong-client"
    if failure == "signature":
        token = id_token_for(attacker, kid=trusted.kid, **arguments)
    else:
        token = id_token_for(trusted, **arguments)
    provider.token_payload = {"id_token": token}
    response = callback(api_context, state=query["state"][0])
    assert response.status_code == 401
    assert not session_cookie_issued(response)


@pytest.mark.parametrize("failure", ["expired", "missing-exp", "missing-iat", "future-iat"])
def test_id_token_expiry_and_issued_at_are_strictly_validated(
    api_context, seeded_tenant, monkeypatch, browser_signing_keys, failure,
):
    trusted = browser_signing_keys[0]
    provider = MockBrowserProvider(trusted)
    configure_flow(api_context, monkeypatch, provider)
    bind_identity(api_context, seeded_tenant.user_one_id)
    _, query = start_login(api_context)
    arguments = {"nonce": query["nonce"][0]}
    if failure == "expired":
        arguments["claims"] = {"exp": int(time()) - 1}
    elif failure == "future-iat":
        arguments["claims"] = {"iat": int(time()) + 300}
    else:
        arguments["omit"] = (failure.removeprefix("missing-"),)
    provider.token_payload = {"id_token": id_token_for(trusted, **arguments)}
    response = callback(api_context, state=query["state"][0])
    assert response.status_code == 401
    assert not session_cookie_issued(response)


@pytest.mark.parametrize(
    "malformed", ["missing-id-token", "invalid-json", "rejected-code"]
)
def test_malformed_token_response_is_rejected_without_cookie(
    api_context, monkeypatch, browser_signing_keys, malformed,
):
    provider = MockBrowserProvider(browser_signing_keys[0])
    configure_flow(api_context, monkeypatch, provider)
    _, query = start_login(api_context)
    if malformed == "invalid-json":
        provider.malformed_json = True
    elif malformed == "rejected-code":
        provider.token_status = 400
    else:
        provider.token_payload = {"access_token": "must-not-be-used-as-identity"}
    response = callback(api_context, state=query["state"][0])
    assert response.status_code == 401
    assert "must-not-be-used-as-identity" not in response.text
    assert not session_cookie_issued(response)


def test_discovery_and_token_endpoint_outages_have_deliberate_safe_semantics(
    api_context, monkeypatch, browser_signing_keys,
):
    discovery_failure = MockBrowserProvider(
        browser_signing_keys[0], discovery_unavailable=True
    )
    configure_flow(api_context, monkeypatch, discovery_failure)
    initiation, _ = start_login(api_context)
    assert initiation.status_code == 503
    assert "ap_oidc_login" not in initiation.headers.get("set-cookie", "")
    with api_context.session_factory() as db:
        assert db.scalar(select(func.count()).select_from(OidcLoginTransaction)) == 0

    token_failure = MockBrowserProvider(browser_signing_keys[0])
    configure_flow(api_context, monkeypatch, token_failure)
    _, query = start_login(api_context)
    token_failure.token_unavailable = True
    response = callback(api_context, state=query["state"][0])
    assert response.status_code == 503
    assert not session_cookie_issued(response)
    with api_context.session_factory() as db:
        transaction = db.scalar(select(OidcLoginTransaction))
        assert transaction.consumed_at is not None
        assert db.scalar(select(func.count()).select_from(BrowserSession)) == 0


def test_provider_without_advertised_pkce_s256_is_rejected(
    api_context, monkeypatch, browser_signing_keys,
):
    provider = MockBrowserProvider(browser_signing_keys[0], pkce_methods=["plain"])
    configure_flow(api_context, monkeypatch, provider)
    response, _ = start_login(api_context)
    assert response.status_code == 503
    assert "ap_oidc_login" not in response.headers.get("set-cookie", "")
    with api_context.session_factory() as db:
        assert db.scalar(select(func.count()).select_from(OidcLoginTransaction)) == 0


@pytest.mark.parametrize("target", [
    "https://evil.example/phish",
    "//evil.example/phish",
    "/\\evil.example/phish",
    "/safe#https://evil.example",
])
def test_open_redirect_targets_are_rejected(
    api_context, monkeypatch, browser_signing_keys, target,
):
    provider = MockBrowserProvider(browser_signing_keys[0])
    configure_flow(api_context, monkeypatch, provider)
    response, _ = start_login(api_context, return_to=target)
    assert response.status_code == 400
    assert "evil.example" not in response.headers.get("location", "")
    with api_context.session_factory() as db:
        assert db.scalar(select(func.count()).select_from(OidcLoginTransaction)) == 0


def test_provider_error_and_local_session_failure_issue_no_session_cookie(
    api_context, seeded_tenant, monkeypatch, browser_signing_keys,
):
    provider = MockBrowserProvider(browser_signing_keys[0])
    configure_flow(api_context, monkeypatch, provider)
    bind_identity(api_context, seeded_tenant.user_one_id)
    _, query = start_login(api_context)
    denied = api_context.client.get(
        "/api/v1/auth/callback?" + urlencode({
            "state": query["state"][0], "error": "access_denied",
            "error_description": "sensitive provider detail",
        }),
        follow_redirects=False,
    )
    assert denied.status_code == 400
    assert "sensitive provider detail" not in denied.text
    assert not session_cookie_issued(denied)

    _, second_query = start_login(api_context)
    provider.token_payload = {"id_token": id_token_for(
        browser_signing_keys[0], nonce=second_query["nonce"][0]
    )}

    def fail_session_creation(*args, **kwargs):
        raise BrowserSessionError("sensitive database detail")

    monkeypatch.setattr(
        auth_module,
        "create_browser_session",
        fail_session_creation,
    )
    failed = callback(api_context, state=second_query["state"][0])
    assert failed.status_code == 503
    assert "sensitive database detail" not in failed.text
    assert not session_cookie_issued(failed)


def test_atomic_concurrent_consumption_allows_exactly_one_winner(tmp_path: Path):
    engine = create_engine(
        f"sqlite+pysqlite:///{tmp_path / 'oidc-concurrency.db'}",
        connect_args={"check_same_thread": False, "timeout": 10},
    )
    OidcLoginTransaction.__table__.create(engine)
    sessions = sessionmaker(bind=engine, expire_on_commit=False)
    settings = browser_settings(database_url="sqlite+pysqlite://")
    with sessions() as db:
        initiated = create_oidc_login_transaction(
            db, settings, return_path="/", now=datetime.now(timezone.utc)
        )
        db.commit()
    barrier = Barrier(2)

    def consume_once() -> str:
        with sessions() as db:
            barrier.wait()
            try:
                consume_oidc_login_transaction(
                    db,
                    state=initiated.state,
                    browser_correlation_token=initiated.browser_correlation_token,
                )
                db.commit()
                return "consumed"
            except OidcLoginTransactionError:
                db.rollback()
                return "rejected"

    with ThreadPoolExecutor(max_workers=2) as executor:
        outcomes = sorted(executor.map(lambda _: consume_once(), range(2)))
    assert outcomes == ["consumed", "rejected"]
    engine.dispose()


def test_new_initiation_prunes_expired_transactions(api_context):
    settings = browser_settings()
    current = datetime.now(timezone.utc)
    with api_context.session_factory() as db:
        create_oidc_login_transaction(
            db,
            settings,
            return_path="/old",
            now=current - timedelta(minutes=10),
        )
        db.commit()
        create_oidc_login_transaction(
            db, settings, return_path="/new", now=current
        )
        db.commit()
        paths = list(db.scalars(select(OidcLoginTransaction.return_path)))
    assert paths == ["/new"]


def test_production_browser_login_configuration_rejects_insecure_urls_and_hides_secrets():
    secret = SecretStr("not-visible-client-secret")
    settings = browser_settings(oidc_client_secret=secret)
    assert "not-visible-client-secret" not in repr(settings)
    assert "not-visible-client-secret" not in repr(
        OidcBrowserClientConfiguration(
            issuer=ISSUER,
            client_id=CLIENT_ID,
            client_secret=secret,
            discovery_url=ISSUER + "/.well-known/openid-configuration",
            allowed_algorithms=("RS256",),
        )
    )
    with pytest.raises(ValidationError):
        browser_settings(
            app_environment="production",
            database_url="postgresql+psycopg://localhost/unused",
            oidc_redirect_uri=REDIRECT_URI,
            browser_frontend_origin=FRONTEND_ORIGIN,
        )
    with pytest.raises(ValidationError):
        browser_settings(oidc_login_transaction_key=SecretStr("not-a-fernet-key"))


def test_missing_browser_login_configuration_fails_closed(
    api_context,
):
    settings = browser_settings(oidc_client_secret=None)
    app.dependency_overrides[get_settings] = lambda: settings
    response = api_context.client.get(
        "/api/v1/auth/login", follow_redirects=False
    )
    assert response.status_code == 503
    assert CLIENT_SECRET not in response.text
    assert "ap_oidc_login" not in response.headers.get("set-cookie", "")
