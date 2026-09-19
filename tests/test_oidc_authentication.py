from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from dataclasses import dataclass, field
from threading import Barrier
from time import monotonic, time
from typing import Any, Callable

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from pydantic import ValidationError
from sqlalchemy import func, select

import app.api.identity as identity_module
from app.core.config import Settings, get_settings
from app.domain.enums import MembershipStatus
from app.domain.models import ExternalHumanIdentity, OrganizationMembership, Vendor
from app.domain.permissions import PermissionCode
from app.main import app
from app.security.oidc import (
    InvalidAccessToken,
    OidcProviderUnavailable,
    OidcTokenVerifier,
    OidcVerifierConfiguration,
)


ISSUER = "https://issuer.example.test"
SECOND_ISSUER = "https://second-issuer.example.test"
AUDIENCE = "ap-api"


@dataclass(frozen=True)
class SigningKey:
    kid: str
    private_key: Any
    jwk: dict[str, Any]


@dataclass
class MutableClock:
    current: float = 0.0

    def __call__(self) -> float:
        return self.current

    def advance(self, seconds: float) -> None:
        self.current += seconds


@dataclass
class MockOidcProvider:
    issuer: str
    signing_keys: list[SigningKey]
    discovery_issuer: str | None = None
    discovery_unavailable: bool = False
    jwks_unavailable: bool = False
    discovery_calls: int = 0
    jwks_calls: int = 0
    client: httpx.Client = field(init=False)

    def __post_init__(self) -> None:
        self.discovery_url = self.issuer + "/.well-known/openid-configuration"
        self.jwks_url = self.issuer + "/jwks"
        self.client = httpx.Client(transport=httpx.MockTransport(self._handle))

    def _handle(self, request: httpx.Request) -> httpx.Response:
        if str(request.url) == self.discovery_url:
            self.discovery_calls += 1
            if self.discovery_unavailable:
                raise httpx.ConnectError("test discovery unavailable", request=request)
            return httpx.Response(200, json={
                "issuer": self.discovery_issuer or self.issuer,
                "jwks_uri": self.jwks_url,
            })
        if str(request.url) == self.jwks_url:
            self.jwks_calls += 1
            if self.jwks_unavailable:
                raise httpx.ConnectError("test JWKS unavailable", request=request)
            return httpx.Response(
                200,
                json={"keys": [deepcopy(key.jwk) for key in self.signing_keys]},
            )
        return httpx.Response(404)

    def verifier(
        self,
        *,
        algorithms: tuple[str, ...] = ("RS256",),
        cache_seconds: int = 300,
        clock: Callable[[], float] = monotonic,
    ) -> OidcTokenVerifier:
        return OidcTokenVerifier(
            OidcVerifierConfiguration(
                issuer=self.issuer,
                audience=AUDIENCE,
                discovery_url=self.discovery_url,
                allowed_algorithms=algorithms,
                clock_skew_seconds=0,
                http_timeout_seconds=0.25,
                jwks_cache_seconds=cache_seconds,
            ),
            http_client=self.client,
            clock=clock,
        )


@pytest.fixture(scope="session")
def signing_keys() -> tuple[SigningKey, SigningKey, SigningKey]:
    def create(kid: str) -> SigningKey:
        private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        jwk = jwt.algorithms.RSAAlgorithm.to_jwk(private_key.public_key(), as_dict=True)
        jwk.update({"kid": kid, "use": "sig", "alg": "RS256"})
        return SigningKey(kid=kid, private_key=private_key, jwk=jwk)

    return create("key-one"), create("key-two"), create("attacker-key")


def token_for(
    key: SigningKey,
    subject: object = "human-one",
    *,
    issuer: str = ISSUER,
    audience: object = AUDIENCE,
    algorithm: str = "RS256",
    claims: dict[str, object] | None = None,
) -> str:
    now = int(time())
    payload: dict[str, object] = {
        "iss": issuer,
        "sub": subject,
        "aud": audience,
        "iat": now,
        "exp": now + 300,
    }
    if claims:
        payload.update(claims)
    return jwt.encode(
        payload,
        key.private_key,
        algorithm=algorithm,
        headers={"kid": key.kid},
    )


def configure_oidc(api_context, monkeypatch, verifier: OidcTokenVerifier) -> None:
    settings = Settings(
        _env_file=None,
        app_environment="testing",
        database_url="sqlite+pysqlite://",
        development_auth_enabled=False,
        oidc_issuer=verifier._configuration.issuer,
        oidc_audience=AUDIENCE,
        oidc_discovery_url=verifier._configuration.discovery_url,
        oidc_clock_skew_seconds=0,
    )
    app.dependency_overrides[get_settings] = lambda: settings
    monkeypatch.setattr(identity_module, "get_oidc_token_verifier", lambda _: verifier)


def bind_identity(api_context, user_id, *, issuer: str = ISSUER, subject: str = "human-one") -> None:
    with api_context.session_factory.begin() as db:
        db.add(ExternalHumanIdentity(user_id=user_id, issuer=issuer, subject=subject))


def oidc_headers(tenant, token: str, *, organization_id=None) -> dict[str, str]:
    return {
        "Authorization": f"Bearer {token}",
        "X-Organization-ID": str(organization_id or tenant.organization_one_id),
    }


def vendors_url(tenant, organization_id=None) -> str:
    return f"/api/v1/organizations/{organization_id or tenant.organization_one_id}/vendors"


def assert_bearer_401(response) -> None:
    assert response.status_code == 401
    assert response.headers["WWW-Authenticate"] == "Bearer"


def test_valid_signed_token_reaches_membership_and_rbac(
    api_context, seeded_tenant, grant_permissions, monkeypatch, signing_keys,
):
    provider = MockOidcProvider(ISSUER, [signing_keys[0]])
    configure_oidc(api_context, monkeypatch, provider.verifier())
    bind_identity(api_context, seeded_tenant.user_one_id)
    grant_permissions(
        seeded_tenant.user_one_id,
        seeded_tenant.organization_one_id,
        PermissionCode.VENDOR_READ,
    )

    response = api_context.client.get(
        vendors_url(seeded_tenant),
        headers=oidc_headers(seeded_tenant, token_for(signing_keys[0])),
    )

    assert response.status_code == 200
    assert provider.discovery_calls == 1
    assert provider.jwks_calls == 1


def test_same_subject_under_different_issuer_does_not_match(
    api_context, seeded_tenant, monkeypatch, signing_keys,
):
    provider = MockOidcProvider(SECOND_ISSUER, [signing_keys[0]])
    configure_oidc(api_context, monkeypatch, provider.verifier())
    bind_identity(api_context, seeded_tenant.user_one_id, issuer=ISSUER)

    response = api_context.client.get(
        vendors_url(seeded_tenant),
        headers=oidc_headers(
            seeded_tenant,
            token_for(signing_keys[0], issuer=SECOND_ISSUER),
        ),
    )

    assert response.status_code == 403


@pytest.mark.parametrize("claims", [
    {"email": "one@example.test"},
    {"name": "One", "email": "one@example.test"},
    {"roles": ["admin"], "groups": ["finance"], "organization_id": "trusted-org"},
])
def test_email_and_name_claims_never_link_a_different_subject(
    api_context, seeded_tenant, monkeypatch, signing_keys, claims,
):
    provider = MockOidcProvider(ISSUER, [signing_keys[0]])
    configure_oidc(api_context, monkeypatch, provider.verifier())
    bind_identity(api_context, seeded_tenant.user_one_id, subject="bound-subject")

    response = api_context.client.get(
        vendors_url(seeded_tenant),
        headers=oidc_headers(
            seeded_tenant,
            token_for(signing_keys[0], subject="different-subject", claims=claims),
        ),
    )

    assert response.status_code == 403


def test_unknown_valid_external_identity_is_forbidden(
    api_context, seeded_tenant, monkeypatch, signing_keys,
):
    provider = MockOidcProvider(ISSUER, [signing_keys[0]])
    configure_oidc(api_context, monkeypatch, provider.verifier())
    with api_context.session_factory() as db:
        before = db.scalar(select(func.count()).select_from(ExternalHumanIdentity))
    response = api_context.client.get(
        vendors_url(seeded_tenant),
        headers=oidc_headers(seeded_tenant, token_for(signing_keys[0], "unbound")),
    )
    assert response.status_code == 403
    with api_context.session_factory() as db:
        assert db.scalar(select(func.count()).select_from(ExternalHumanIdentity)) == before


def test_missing_bearer_is_unauthorized_when_oidc_is_required(
    api_context, seeded_tenant, monkeypatch, signing_keys,
):
    provider = MockOidcProvider(ISSUER, [signing_keys[0]])
    configure_oidc(api_context, monkeypatch, provider.verifier())
    response = api_context.client.get(
        vendors_url(seeded_tenant),
        headers={"X-Organization-ID": str(seeded_tenant.organization_one_id)},
    )
    assert_bearer_401(response)


@pytest.mark.parametrize("case", [
    "malformed",
    "invalid-signature",
    "expired",
    "future-nbf",
    "wrong-issuer",
    "wrong-audience",
    "missing-sub",
    "missing-aud",
    "missing-exp",
    "missing-iat",
    "empty-sub",
    "non-string-sub",
    "alg-none",
    "algorithm-confusion",
    "non-allowlisted",
])
def test_invalid_tokens_return_bearer_401(
    api_context, seeded_tenant, monkeypatch, signing_keys, case,
):
    trusted, _, attacker = signing_keys
    provider = MockOidcProvider(ISSUER, [trusted])
    configure_oidc(api_context, monkeypatch, provider.verifier())
    bind_identity(api_context, seeded_tenant.user_one_id)
    now = int(time())

    if case == "malformed":
        token = "not-a-jwt"
    elif case == "invalid-signature":
        token = token_for(SigningKey(trusted.kid, attacker.private_key, attacker.jwk))
    elif case == "expired":
        token = token_for(trusted, claims={"exp": now - 1})
    elif case == "future-nbf":
        token = token_for(trusted, claims={"nbf": now + 120})
    elif case == "wrong-issuer":
        token = token_for(trusted, issuer=SECOND_ISSUER)
    elif case == "wrong-audience":
        token = token_for(trusted, audience="other-api")
    elif case.startswith("missing-"):
        missing = case.removeprefix("missing-")
        claims = {"iss": ISSUER, "sub": "human-one", "aud": AUDIENCE,
                  "iat": now, "exp": now + 300}
        del claims[missing]
        token = jwt.encode(claims, trusted.private_key, algorithm="RS256",
                           headers={"kid": trusted.kid})
    elif case == "empty-sub":
        token = token_for(trusted, subject="")
    elif case == "non-string-sub":
        token = token_for(trusted, subject=42)
    elif case == "alg-none":
        claims = {"iss": ISSUER, "sub": "human-one", "aud": AUDIENCE,
                  "iat": now, "exp": now + 300}
        token = jwt.encode(claims, None, algorithm="none", headers={"kid": trusted.kid})
    elif case == "algorithm-confusion":
        claims = {"iss": ISSUER, "sub": "human-one", "aud": AUDIENCE,
                  "iat": now, "exp": now + 300}
        token = jwt.encode(claims, "attacker-secret-that-is-at-least-32-bytes", algorithm="HS256",
                           headers={"kid": trusted.kid})
    else:
        token = token_for(trusted, algorithm="PS256")

    response = api_context.client.get(
        vendors_url(seeded_tenant),
        headers=oidc_headers(seeded_tenant, token),
    )
    assert_bearer_401(response)


def test_unknown_kid_has_one_bounded_refresh_then_returns_401(
    api_context, seeded_tenant, monkeypatch, signing_keys,
):
    trusted, _, unknown = signing_keys
    provider = MockOidcProvider(ISSUER, [trusted])
    configure_oidc(api_context, monkeypatch, provider.verifier())
    token = token_for(unknown)

    first = api_context.client.get(
        vendors_url(seeded_tenant), headers=oidc_headers(seeded_tenant, token),
    )
    second = api_context.client.get(
        vendors_url(seeded_tenant), headers=oidc_headers(seeded_tenant, token),
    )

    assert_bearer_401(first)
    assert_bearer_401(second)
    assert provider.jwks_calls == 2


def test_concurrent_unknown_kid_requests_share_one_forced_refresh(signing_keys):
    trusted, _, unknown = signing_keys
    provider = MockOidcProvider(ISSUER, [trusted])
    verifier = provider.verifier()
    verifier.verify(token_for(trusted))
    unknown_token = token_for(unknown)
    barrier = Barrier(8)

    def verify_unknown() -> str:
        barrier.wait()
        try:
            verifier.verify(unknown_token)
        except InvalidAccessToken:
            return "invalid"
        return "unexpected"

    with ThreadPoolExecutor(max_workers=8) as executor:
        results = list(executor.map(lambda _: verify_unknown(), range(8)))

    assert results == ["invalid"] * 8
    assert provider.jwks_calls == 2


def test_rotated_signing_key_succeeds_after_controlled_refresh(
    api_context, seeded_tenant, grant_permissions, monkeypatch, signing_keys,
):
    first_key, rotated_key, _ = signing_keys
    provider = MockOidcProvider(ISSUER, [first_key])
    configure_oidc(api_context, monkeypatch, provider.verifier())
    bind_identity(api_context, seeded_tenant.user_one_id)
    grant_permissions(seeded_tenant.user_one_id, seeded_tenant.organization_one_id,
                      PermissionCode.VENDOR_READ)

    first = api_context.client.get(
        vendors_url(seeded_tenant),
        headers=oidc_headers(seeded_tenant, token_for(first_key)),
    )
    provider.signing_keys = [rotated_key]
    rotated = api_context.client.get(
        vendors_url(seeded_tenant),
        headers=oidc_headers(seeded_tenant, token_for(rotated_key)),
    )

    assert first.status_code == 200
    assert rotated.status_code == 200
    assert provider.jwks_calls == 2


def test_unknown_kid_cooldown_is_bounded_and_does_not_mislabel_new_kid(
    signing_keys,
):
    trusted, rotated, unknown = signing_keys
    clock = MutableClock()
    provider = MockOidcProvider(ISSUER, [trusted])
    verifier = provider.verifier(clock=clock)
    verifier.verify(token_for(trusted))

    with pytest.raises(InvalidAccessToken):
        verifier.verify(token_for(unknown))
    provider.signing_keys = [rotated]

    # A different kid cannot bypass the global refresh rate limit, but it is
    # reported as temporary unavailability rather than as a proven bad token.
    with pytest.raises(OidcProviderUnavailable):
        verifier.verify(token_for(rotated))
    assert provider.jwks_calls == 2

    clock.advance(30)
    assert verifier.verify(token_for(rotated)).subject == "human-one"
    assert provider.jwks_calls == 3


def test_provider_outage_uses_unexpired_validated_cache(
    api_context, seeded_tenant, grant_permissions, monkeypatch, signing_keys,
):
    provider = MockOidcProvider(ISSUER, [signing_keys[0]])
    configure_oidc(api_context, monkeypatch, provider.verifier())
    bind_identity(api_context, seeded_tenant.user_one_id)
    grant_permissions(seeded_tenant.user_one_id, seeded_tenant.organization_one_id,
                      PermissionCode.VENDOR_READ)
    headers = oidc_headers(seeded_tenant, token_for(signing_keys[0]))

    assert api_context.client.get(vendors_url(seeded_tenant), headers=headers).status_code == 200
    provider.discovery_unavailable = True
    provider.jwks_unavailable = True
    assert api_context.client.get(vendors_url(seeded_tenant), headers=headers).status_code == 200
    assert provider.discovery_calls == provider.jwks_calls == 1


def test_provider_outage_without_cache_returns_503(
    api_context, seeded_tenant, monkeypatch, signing_keys,
):
    provider = MockOidcProvider(ISSUER, [signing_keys[0]], discovery_unavailable=True)
    configure_oidc(api_context, monkeypatch, provider.verifier())
    response = api_context.client.get(
        vendors_url(seeded_tenant),
        headers=oidc_headers(seeded_tenant, token_for(signing_keys[0])),
    )
    assert response.status_code == 503


def test_discovery_outage_after_cache_expiry_does_not_use_stale_metadata(
    api_context, seeded_tenant, grant_permissions, monkeypatch, signing_keys,
):
    clock = MutableClock()
    provider = MockOidcProvider(ISSUER, [signing_keys[0]])
    configure_oidc(
        api_context,
        monkeypatch,
        provider.verifier(cache_seconds=10, clock=clock),
    )
    bind_identity(api_context, seeded_tenant.user_one_id)
    grant_permissions(seeded_tenant.user_one_id, seeded_tenant.organization_one_id,
                      PermissionCode.VENDOR_READ)
    headers = oidc_headers(seeded_tenant, token_for(signing_keys[0]))
    assert api_context.client.get(vendors_url(seeded_tenant), headers=headers).status_code == 200

    clock.advance(10)
    provider.discovery_unavailable = True
    assert api_context.client.get(vendors_url(seeded_tenant), headers=headers).status_code == 503
    assert provider.discovery_calls == 2
    assert provider.jwks_calls == 1


def test_jwks_outage_after_cache_expiry_does_not_use_stale_keys(
    api_context, seeded_tenant, grant_permissions, monkeypatch, signing_keys,
):
    clock = MutableClock()
    provider = MockOidcProvider(ISSUER, [signing_keys[0]])
    configure_oidc(
        api_context,
        monkeypatch,
        provider.verifier(cache_seconds=10, clock=clock),
    )
    bind_identity(api_context, seeded_tenant.user_one_id)
    grant_permissions(seeded_tenant.user_one_id, seeded_tenant.organization_one_id,
                      PermissionCode.VENDOR_READ)
    headers = oidc_headers(seeded_tenant, token_for(signing_keys[0]))
    assert api_context.client.get(vendors_url(seeded_tenant), headers=headers).status_code == 200

    clock.advance(10)
    provider.jwks_unavailable = True
    assert api_context.client.get(vendors_url(seeded_tenant), headers=headers).status_code == 503
    assert provider.discovery_calls == 2
    assert provider.jwks_calls == 2


def test_failed_unknown_kid_refresh_remains_503_until_bounded_retry(signing_keys):
    trusted, rotated, _ = signing_keys
    clock = MutableClock()
    provider = MockOidcProvider(ISSUER, [trusted])
    verifier = provider.verifier(clock=clock)
    verifier.verify(token_for(trusted))
    provider.jwks_unavailable = True

    with pytest.raises(OidcProviderUnavailable):
        verifier.verify(token_for(rotated))
    provider.jwks_unavailable = False
    provider.signing_keys = [rotated]
    with pytest.raises(OidcProviderUnavailable):
        verifier.verify(token_for(rotated))
    assert provider.jwks_calls == 2

    clock.advance(30)
    assert verifier.verify(token_for(rotated)).subject == "human-one"
    assert provider.jwks_calls == 3


def test_changed_validated_jwks_uri_never_reuses_obsolete_cache(signing_keys):
    trusted, rotated, _ = signing_keys
    clock = MutableClock()
    provider = MockOidcProvider(ISSUER, [trusted])
    verifier = provider.verifier(cache_seconds=10, clock=clock)
    verifier.verify(token_for(trusted))
    obsolete_jwks_uri = provider.jwks_url

    clock.advance(10)
    provider.jwks_url = provider.issuer + "/rotated-jwks"
    provider.signing_keys = [rotated]
    assert verifier.verify(token_for(rotated)).subject == "human-one"

    with pytest.raises(OidcProviderUnavailable):
        verifier._get_signing_key(obsolete_jwks_uri, trusted.kid, "RS256")


def test_discovery_issuer_mismatch_fails_closed(
    api_context, seeded_tenant, monkeypatch, signing_keys,
):
    provider = MockOidcProvider(ISSUER, [signing_keys[0]], discovery_issuer=SECOND_ISSUER)
    configure_oidc(api_context, monkeypatch, provider.verifier())
    response = api_context.client.get(
        vendors_url(seeded_tenant),
        headers=oidc_headers(seeded_tenant, token_for(signing_keys[0])),
    )
    assert response.status_code == 503


@pytest.mark.parametrize("environment", ["production", "staging"])
def test_production_header_spoof_is_rejected(
    api_context, seeded_tenant, environment,
):
    app.dependency_overrides[get_settings] = lambda: Settings(
        _env_file=None,
        app_environment=environment,
        database_url="postgresql+psycopg://localhost/unused",
        development_auth_enabled=True,
        oidc_issuer=ISSUER,
        oidc_audience=AUDIENCE,
    )
    response = api_context.client.get(
        vendors_url(seeded_tenant), headers=seeded_tenant.headers_for_one(),
    )
    assert response.status_code == 400
    assert str(seeded_tenant.user_one_id) not in response.text


@pytest.mark.parametrize("environment", ["production", "staging"])
def test_missing_production_oidc_configuration_fails_closed(
    api_context, seeded_tenant, environment,
):
    app.dependency_overrides[get_settings] = lambda: Settings(
        _env_file=None,
        app_environment=environment,
        database_url="postgresql+psycopg://localhost/unused",
    )
    response = api_context.client.get(
        vendors_url(seeded_tenant),
        headers={
            "Authorization": "Bearer opaque-token",
            "X-Organization-ID": str(seeded_tenant.organization_one_id),
        },
    )
    assert response.status_code == 503


def test_development_header_is_disabled_by_default(api_context, seeded_tenant):
    app.dependency_overrides[get_settings] = lambda: Settings(
        _env_file=None,
        app_environment="testing",
        database_url="sqlite+pysqlite://",
    )
    response = api_context.client.get(
        vendors_url(seeded_tenant), headers=seeded_tenant.headers_for_one(),
    )
    assert response.status_code == 400


def test_development_header_requires_explicit_gate(
    api_context, seeded_tenant, grant_permissions,
):
    grant_permissions(seeded_tenant.user_one_id, seeded_tenant.organization_one_id,
                      PermissionCode.VENDOR_READ)
    response = api_context.client.get(
        vendors_url(seeded_tenant), headers=seeded_tenant.headers_for_one(),
    )
    assert response.status_code == 200


def test_bearer_and_development_header_cannot_substitute_identity(
    api_context, seeded_tenant, monkeypatch,
):
    monkeypatch.setattr(
        identity_module,
        "get_oidc_token_verifier",
        lambda _: pytest.fail("ambiguous credentials must be rejected before verification"),
    )
    headers = seeded_tenant.headers_for_two()
    headers["Authorization"] = "Bearer irrelevant"
    response = api_context.client.get(vendors_url(seeded_tenant), headers=headers)
    assert response.status_code == 400


def test_inactive_membership_remains_forbidden(
    api_context, seeded_tenant, grant_permissions, monkeypatch, signing_keys,
):
    provider = MockOidcProvider(ISSUER, [signing_keys[0]])
    configure_oidc(api_context, monkeypatch, provider.verifier())
    bind_identity(api_context, seeded_tenant.user_one_id)
    grant_permissions(seeded_tenant.user_one_id, seeded_tenant.organization_one_id,
                      PermissionCode.VENDOR_READ)
    with api_context.session_factory.begin() as db:
        membership = db.scalar(select(OrganizationMembership).where(
            OrganizationMembership.user_id == seeded_tenant.user_one_id,
            OrganizationMembership.organization_id == seeded_tenant.organization_one_id,
        ))
        membership.status = MembershipStatus.INACTIVE

    response = api_context.client.get(
        vendors_url(seeded_tenant),
        headers=oidc_headers(seeded_tenant, token_for(signing_keys[0])),
    )
    assert response.status_code == 403


def test_missing_permission_remains_forbidden(
    api_context, seeded_tenant, monkeypatch, signing_keys,
):
    provider = MockOidcProvider(ISSUER, [signing_keys[0]])
    configure_oidc(api_context, monkeypatch, provider.verifier())
    bind_identity(api_context, seeded_tenant.user_one_id)
    response = api_context.client.get(
        vendors_url(seeded_tenant),
        headers=oidc_headers(seeded_tenant, token_for(signing_keys[0])),
    )
    assert response.status_code == 403


def test_organization_a_grant_cannot_authorize_organization_b(
    api_context, seeded_tenant, grant_permissions, monkeypatch, signing_keys,
):
    provider = MockOidcProvider(ISSUER, [signing_keys[0]])
    configure_oidc(api_context, monkeypatch, provider.verifier())
    bind_identity(api_context, seeded_tenant.user_one_id)
    grant_permissions(seeded_tenant.user_one_id, seeded_tenant.organization_one_id,
                      PermissionCode.VENDOR_READ)
    with api_context.session_factory.begin() as db:
        db.add(OrganizationMembership(
            user_id=seeded_tenant.user_one_id,
            organization_id=seeded_tenant.organization_two_id,
            status=MembershipStatus.ACTIVE,
        ))

    response = api_context.client.get(
        vendors_url(seeded_tenant, seeded_tenant.organization_two_id),
        headers=oidc_headers(
            seeded_tenant,
            token_for(signing_keys[0]),
            organization_id=seeded_tenant.organization_two_id,
        ),
    )
    assert response.status_code == 403


def test_denied_business_mutation_has_no_side_effect(
    api_context, seeded_tenant, monkeypatch, signing_keys,
):
    provider = MockOidcProvider(ISSUER, [signing_keys[0]])
    configure_oidc(api_context, monkeypatch, provider.verifier())
    bind_identity(api_context, seeded_tenant.user_one_id)
    with api_context.session_factory() as db:
        before = db.scalar(select(func.count()).select_from(Vendor))

    response = api_context.client.post(
        vendors_url(seeded_tenant),
        headers=oidc_headers(seeded_tenant, token_for(signing_keys[0])),
        json={"name": "Must not be created"},
    )

    assert response.status_code == 403
    with api_context.session_factory() as db:
        assert db.scalar(select(func.count()).select_from(Vendor)) == before


@pytest.mark.parametrize("algorithms", ["HS256", "RS256,HS256", ""])
def test_symmetric_or_empty_algorithm_configuration_is_rejected(algorithms):
    with pytest.raises(ValidationError):
        Settings(_env_file=None, oidc_allowed_algorithms=algorithms)


@pytest.mark.parametrize("field,value", [
    ("oidc_issuer", "http://issuer.example.test"),
    ("oidc_discovery_url", "http://issuer.example.test/discovery"),
])
def test_non_https_oidc_configuration_is_rejected_outside_development(field, value):
    oidc_settings = {"oidc_issuer": ISSUER, "oidc_audience": AUDIENCE}
    oidc_settings[field] = value
    with pytest.raises(ValidationError):
        Settings(
            _env_file=None,
            app_environment="production",
            database_url="postgresql+psycopg://localhost/unused",
            **oidc_settings,
        )
