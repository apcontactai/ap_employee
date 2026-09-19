from __future__ import annotations

from dataclasses import dataclass, field
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import httpx
from pydantic import SecretStr

from app.security.oidc import (
    OidcProviderUnavailable,
    OidcTokenVerifier,
    OidcVerifierConfiguration,
    VerifiedOidcIdToken,
)


class OidcCodeExchangeRejected(Exception):
    """The provider rejected or returned an unusable authorization-code response."""


@dataclass(frozen=True)
class OidcBrowserClientConfiguration:
    issuer: str
    client_id: str
    discovery_url: str
    allowed_algorithms: tuple[str, ...]
    client_secret: SecretStr = field(repr=False)
    clock_skew_seconds: int = 60
    http_timeout_seconds: float = 5.0
    jwks_cache_seconds: int = 300
    require_https: bool = True


class OidcBrowserClient:
    """Provider-neutral OIDC Authorization Code + PKCE client boundary."""

    def __init__(
        self,
        configuration: OidcBrowserClientConfiguration,
        *,
        http_client: httpx.Client | None = None,
    ) -> None:
        if not configuration.client_id or not configuration.client_secret.get_secret_value():
            raise ValueError("OIDC browser client credentials are required.")
        self._configuration = configuration
        self._http_client = http_client or httpx.Client(
            timeout=configuration.http_timeout_seconds,
            follow_redirects=False,
        )
        self._verifier = OidcTokenVerifier(
            OidcVerifierConfiguration(
                issuer=configuration.issuer,
                audience=configuration.client_id,
                discovery_url=configuration.discovery_url,
                allowed_algorithms=configuration.allowed_algorithms,
                clock_skew_seconds=configuration.clock_skew_seconds,
                http_timeout_seconds=configuration.http_timeout_seconds,
                jwks_cache_seconds=configuration.jwks_cache_seconds,
                require_https=configuration.require_https,
            ),
            http_client=self._http_client,
        )

    def authorization_url(
        self,
        *,
        redirect_uri: str,
        state: str,
        nonce: str,
        code_challenge: str,
    ) -> str:
        metadata = self._verifier.authorization_metadata()
        parameters = {
            "response_type": "code",
            "client_id": self._configuration.client_id,
            "redirect_uri": redirect_uri,
            "scope": "openid",
            "state": state,
            "nonce": nonce,
            "code_challenge": code_challenge,
            "code_challenge_method": "S256",
        }
        parts = urlsplit(metadata.authorization_endpoint)
        existing = parse_qsl(parts.query, keep_blank_values=True)
        if {name for name, _ in existing}.intersection(parameters):
            raise OidcProviderUnavailable(
                "OIDC browser login metadata is unavailable."
            )
        query = urlencode([*existing, *parameters.items()])
        return urlunsplit((parts.scheme, parts.netloc, parts.path, query, ""))

    def exchange_code(
        self,
        *,
        code: str,
        redirect_uri: str,
        pkce_verifier: str,
    ) -> VerifiedOidcIdToken:
        metadata = self._verifier.authorization_metadata()
        try:
            response = self._http_client.post(
                metadata.token_endpoint,
                data={
                    "grant_type": "authorization_code",
                    "code": code,
                    "redirect_uri": redirect_uri,
                    "code_verifier": pkce_verifier,
                },
                auth=httpx.BasicAuth(
                    self._configuration.client_id,
                    self._configuration.client_secret.get_secret_value(),
                ),
                headers={"Accept": "application/json"},
                timeout=self._configuration.http_timeout_seconds,
            )
        except httpx.HTTPError as error:
            raise OidcProviderUnavailable("OIDC provider is unavailable.") from error

        if response.status_code >= 500:
            raise OidcProviderUnavailable("OIDC provider is unavailable.")
        if response.status_code < 200 or response.status_code >= 300:
            raise OidcCodeExchangeRejected("OIDC authorization code was rejected.")
        try:
            payload = response.json()
        except ValueError as error:
            raise OidcCodeExchangeRejected(
                "OIDC token response is invalid."
            ) from error
        if not isinstance(payload, dict):
            raise OidcCodeExchangeRejected("OIDC token response is invalid.")
        id_token = payload.get("id_token")
        if not isinstance(id_token, str) or not id_token:
            raise OidcCodeExchangeRejected("OIDC token response is invalid.")
        return self._verifier.verify_id_token(id_token)
