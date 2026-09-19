from __future__ import annotations

from dataclasses import dataclass
from threading import Lock
from time import monotonic
from typing import Callable
from urllib.parse import urlparse

import httpx
import jwt


@dataclass(frozen=True)
class VerifiedOidcIdentity:
    issuer: str
    subject: str
    expires_at: int


class InvalidAccessToken(Exception):
    """The supplied bearer token cannot establish an authenticated identity."""


class OidcProviderUnavailable(Exception):
    """Validated OIDC metadata or signing keys are temporarily unavailable."""


@dataclass(frozen=True)
class OidcVerifierConfiguration:
    issuer: str
    audience: str
    discovery_url: str
    allowed_algorithms: tuple[str, ...]
    clock_skew_seconds: int = 60
    http_timeout_seconds: float = 5.0
    jwks_cache_seconds: int = 300
    require_https: bool = True


@dataclass(frozen=True)
class _DiscoveryMetadata:
    issuer: str
    jwks_uri: str


@dataclass(frozen=True)
class _ForcedJwksRefresh:
    jwks_uri: str
    key_id: str
    attempted_at: float
    succeeded: bool


class OidcTokenVerifier:
    """Verify one configured issuer's JWT access tokens using discovery and JWKS."""

    _ASYMMETRIC_ALGORITHMS = frozenset({
        "RS256", "RS384", "RS512",
        "PS256", "PS384", "PS512",
        "ES256", "ES384", "ES512",
        "EdDSA",
    })

    def __init__(
        self,
        configuration: OidcVerifierConfiguration,
        *,
        http_client: httpx.Client | None = None,
        clock: Callable[[], float] = monotonic,
    ) -> None:
        if not configuration.issuer or not configuration.audience:
            raise ValueError("OIDC issuer and audience are required.")
        if not configuration.allowed_algorithms or not set(
            configuration.allowed_algorithms
        ).issubset(self._ASYMMETRIC_ALGORITHMS):
            raise ValueError("OIDC algorithms must be an explicit asymmetric allowlist.")
        for url in (configuration.issuer, configuration.discovery_url):
            if configuration.require_https and urlparse(url).scheme.lower() != "https":
                raise ValueError("OIDC endpoints must use HTTPS.")

        self._configuration = configuration
        self._http_client = http_client or httpx.Client(
            timeout=configuration.http_timeout_seconds,
            follow_redirects=False,
        )
        self._clock = clock
        self._lock = Lock()
        self._metadata: _DiscoveryMetadata | None = None
        self._metadata_expires_at = 0.0
        self._jwks: jwt.PyJWKSet | None = None
        self._jwks_uri: str | None = None
        self._jwks_expires_at = 0.0
        self._last_forced_jwks_refresh: _ForcedJwksRefresh | None = None
        self._refresh_cooldown_seconds = min(30, configuration.jwks_cache_seconds)

    def verify(self, token: str) -> VerifiedOidcIdentity:
        if not token or not isinstance(token, str):
            raise InvalidAccessToken("Bearer token is invalid.")
        try:
            header = jwt.get_unverified_header(token)
        except jwt.PyJWTError as error:
            raise InvalidAccessToken("Bearer token is invalid.") from error

        algorithm = header.get("alg")
        key_id = header.get("kid")
        if algorithm not in self._configuration.allowed_algorithms:
            raise InvalidAccessToken("Bearer token is invalid.")
        if not isinstance(key_id, str) or not key_id.strip():
            raise InvalidAccessToken("Bearer token is invalid.")

        metadata = self._get_metadata()
        signing_key = self._get_signing_key(metadata.jwks_uri, key_id, algorithm)
        try:
            claims = jwt.decode(
                token,
                key=signing_key.key,
                algorithms=list(self._configuration.allowed_algorithms),
                audience=self._configuration.audience,
                issuer=self._configuration.issuer,
                leeway=self._configuration.clock_skew_seconds,
                options={
                    "require": ["iss", "sub", "aud", "exp", "iat"],
                    "verify_signature": True,
                    "verify_iss": True,
                    "verify_aud": True,
                    "verify_exp": True,
                    "verify_iat": True,
                    "verify_nbf": True,
                },
            )
        except jwt.PyJWTError as error:
            raise InvalidAccessToken("Bearer token is invalid.") from error

        subject = claims.get("sub")
        issuer = claims.get("iss")
        expires_at = claims.get("exp")
        if not isinstance(subject, str) or not subject.strip():
            raise InvalidAccessToken("Bearer token is invalid.")
        if issuer != self._configuration.issuer or not isinstance(expires_at, int):
            raise InvalidAccessToken("Bearer token is invalid.")
        return VerifiedOidcIdentity(
            issuer=issuer,
            subject=subject,
            expires_at=expires_at,
        )

    def _get_metadata(self) -> _DiscoveryMetadata:
        now = self._clock()
        with self._lock:
            if self._metadata is not None and now < self._metadata_expires_at:
                return self._metadata
            payload = self._fetch_json(self._configuration.discovery_url)
            issuer = payload.get("issuer")
            jwks_uri = payload.get("jwks_uri")
            if issuer != self._configuration.issuer:
                raise OidcProviderUnavailable("OIDC metadata is unavailable.")
            if not isinstance(jwks_uri, str) or not jwks_uri:
                raise OidcProviderUnavailable("OIDC metadata is unavailable.")
            if (
                self._configuration.require_https
                and urlparse(jwks_uri).scheme.lower() != "https"
            ):
                raise OidcProviderUnavailable("OIDC metadata is unavailable.")
            self._metadata = _DiscoveryMetadata(issuer=issuer, jwks_uri=jwks_uri)
            self._metadata_expires_at = now + self._configuration.jwks_cache_seconds
            return self._metadata

    def _get_signing_key(self, jwks_uri: str, key_id: str, algorithm: str) -> jwt.PyJWK:
        jwks = self._get_jwks(jwks_uri)
        key = self._find_key(jwks, key_id, algorithm)
        if key is not None:
            return key

        now = self._clock()
        with self._lock:
            if self._metadata is None or self._metadata.jwks_uri != jwks_uri:
                raise OidcProviderUnavailable("OIDC signing keys are unavailable.")

            current_jwks = self._jwks if self._jwks_uri == jwks_uri else None
            if current_jwks is not None:
                key = self._find_key(current_jwks, key_id, algorithm)
                if key is not None:
                    return key

            previous = self._last_forced_jwks_refresh
            in_cooldown = (
                previous is not None
                and previous.jwks_uri == jwks_uri
                and now - previous.attempted_at < self._refresh_cooldown_seconds
            )
            if in_cooldown:
                if previous.succeeded and previous.key_id == key_id:
                    raise InvalidAccessToken("Bearer token is invalid.")
                raise OidcProviderUnavailable("OIDC signing keys are unavailable.")

            self._last_forced_jwks_refresh = _ForcedJwksRefresh(
                jwks_uri=jwks_uri,
                key_id=key_id,
                attempted_at=now,
                succeeded=False,
            )
            jwks = self._fetch_jwks(jwks_uri, now)
            self._last_forced_jwks_refresh = _ForcedJwksRefresh(
                jwks_uri=jwks_uri,
                key_id=key_id,
                attempted_at=now,
                succeeded=True,
            )
            key = self._find_key(jwks, key_id, algorithm)
            if key is None:
                raise InvalidAccessToken("Bearer token is invalid.")
            return key

    def _get_jwks(self, jwks_uri: str) -> jwt.PyJWKSet:
        now = self._clock()
        with self._lock:
            if self._metadata is None or self._metadata.jwks_uri != jwks_uri:
                raise OidcProviderUnavailable("OIDC signing keys are unavailable.")
            if (
                self._jwks is not None
                and self._jwks_uri == jwks_uri
                and now < self._jwks_expires_at
            ):
                return self._jwks
            return self._fetch_jwks(jwks_uri, now)

    def _fetch_jwks(self, jwks_uri: str, now: float) -> jwt.PyJWKSet:
        payload = self._fetch_json(jwks_uri)
        try:
            jwks = jwt.PyJWKSet.from_dict(payload)
        except (jwt.PyJWKError, KeyError, TypeError, ValueError) as error:
            raise OidcProviderUnavailable("OIDC signing keys are unavailable.") from error
        if not jwks.keys:
            raise OidcProviderUnavailable("OIDC signing keys are unavailable.")
        self._jwks = jwks
        self._jwks_uri = jwks_uri
        self._jwks_expires_at = now + self._configuration.jwks_cache_seconds
        return jwks

    @staticmethod
    def _find_key(jwks: jwt.PyJWKSet, key_id: str, algorithm: str) -> jwt.PyJWK | None:
        for key in jwks.keys:
            if key.key_id != key_id:
                continue
            if key.public_key_use not in {None, "sig"}:
                continue
            if key.algorithm_name != algorithm:
                continue
            return key
        return None

    def _fetch_json(self, url: str) -> dict[str, object]:
        try:
            response = self._http_client.get(
                url,
                headers={"Accept": "application/json"},
                timeout=self._configuration.http_timeout_seconds,
            )
            response.raise_for_status()
            payload = response.json()
        except (httpx.HTTPError, ValueError) as error:
            raise OidcProviderUnavailable("OIDC provider is unavailable.") from error
        if not isinstance(payload, dict):
            raise OidcProviderUnavailable("OIDC provider is unavailable.")
        return payload
