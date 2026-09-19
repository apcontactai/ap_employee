from __future__ import annotations

from base64 import urlsafe_b64encode
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import hmac
import re
import secrets
from urllib.parse import urlparse
from uuid import UUID

from cryptography.fernet import Fernet, InvalidToken
from sqlalchemy import delete, update
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.domain.models import OidcLoginTransaction


_STATE_DIGEST_DOMAIN = b"ap-employee:oidc-login-state:v1\0"
_CORRELATION_DIGEST_DOMAIN = b"ap-employee:oidc-login-browser:v1\0"
_NONCE_DIGEST_DOMAIN = b"ap-employee:oidc-login-nonce:v1\0"
_OPAQUE_VALUE = re.compile(r"^[A-Za-z0-9_-]{43,512}$")


class OidcLoginTransactionError(ValueError):
    pass


@dataclass(frozen=True)
class InitiatedOidcLogin:
    transaction_id: UUID
    expires_at: datetime
    return_path: str
    state: str = field(repr=False)
    nonce: str = field(repr=False)
    code_challenge: str = field(repr=False)
    browser_correlation_token: str = field(repr=False)


@dataclass(frozen=True)
class ConsumedOidcLogin:
    transaction_id: UUID
    return_path: str
    nonce_digest: str = field(repr=False)
    pkce_verifier_ciphertext: str = field(repr=False)


def _utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _now_utc() -> datetime:
    return datetime.now(timezone.utc)


def _digest(domain: bytes, value: str) -> str:
    return sha256(domain + value.encode("utf-8")).hexdigest()


def _fernet(settings: Settings) -> Fernet:
    if settings.oidc_login_transaction_key is None:
        raise OidcLoginTransactionError("OIDC browser login is not configured.")
    try:
        return Fernet(
            settings.oidc_login_transaction_key.get_secret_value().encode("ascii")
        )
    except (ValueError, UnicodeEncodeError) as error:
        raise OidcLoginTransactionError(
            "OIDC browser login is not configured."
        ) from error


def validate_return_path(value: str) -> str:
    if not value or len(value) > 2048:
        raise OidcLoginTransactionError("Post-login return path is invalid.")
    if not value.startswith("/") or value.startswith("//") or "\\" in value:
        raise OidcLoginTransactionError("Post-login return path is invalid.")
    if any(ord(character) < 32 for character in value):
        raise OidcLoginTransactionError("Post-login return path is invalid.")
    parsed = urlparse(value)
    if parsed.scheme or parsed.netloc or parsed.fragment:
        raise OidcLoginTransactionError("Post-login return path is invalid.")
    return value


def build_frontend_redirect(settings: Settings, return_path: str) -> str:
    if settings.browser_frontend_origin is None:
        raise OidcLoginTransactionError("OIDC browser login is not configured.")
    safe_path = validate_return_path(return_path)
    return settings.browser_frontend_origin.rstrip("/") + safe_path


def create_oidc_login_transaction(
    db: Session,
    settings: Settings,
    *,
    return_path: str,
    now: datetime | None = None,
) -> InitiatedOidcLogin:
    created_at = _utc(now or _now_utc())
    expires_at = created_at + timedelta(
        seconds=settings.oidc_login_transaction_lifetime_seconds
    )
    safe_return_path = validate_return_path(return_path)
    state = secrets.token_urlsafe(32)
    nonce = secrets.token_urlsafe(32)
    pkce_verifier = secrets.token_urlsafe(64)
    browser_correlation_token = secrets.token_urlsafe(32)
    code_challenge = urlsafe_b64encode(
        sha256(pkce_verifier.encode("ascii")).digest()
    ).rstrip(b"=").decode("ascii")

    db.execute(
        delete(OidcLoginTransaction).where(
            OidcLoginTransaction.expires_at <= created_at
        )
    )
    transaction = OidcLoginTransaction(
        state_digest=_digest(_STATE_DIGEST_DOMAIN, state),
        browser_correlation_digest=_digest(
            _CORRELATION_DIGEST_DOMAIN, browser_correlation_token
        ),
        nonce_digest=_digest(_NONCE_DIGEST_DOMAIN, nonce),
        pkce_verifier_ciphertext=_fernet(settings).encrypt(
            pkce_verifier.encode("ascii")
        ).decode("ascii"),
        return_path=safe_return_path,
        created_at=created_at,
        expires_at=expires_at,
    )
    db.add(transaction)
    db.flush()
    return InitiatedOidcLogin(
        transaction_id=transaction.id,
        expires_at=expires_at,
        return_path=safe_return_path,
        state=state,
        nonce=nonce,
        code_challenge=code_challenge,
        browser_correlation_token=browser_correlation_token,
    )


def consume_oidc_login_transaction(
    db: Session,
    *,
    state: str,
    browser_correlation_token: str,
    now: datetime | None = None,
) -> ConsumedOidcLogin:
    if not _OPAQUE_VALUE.fullmatch(state) or not _OPAQUE_VALUE.fullmatch(
        browser_correlation_token
    ):
        raise OidcLoginTransactionError("OIDC login transaction is invalid.")
    consumed_at = _utc(now or _now_utc())
    statement = (
        update(OidcLoginTransaction)
        .where(
            OidcLoginTransaction.state_digest
            == _digest(_STATE_DIGEST_DOMAIN, state),
            OidcLoginTransaction.browser_correlation_digest
            == _digest(_CORRELATION_DIGEST_DOMAIN, browser_correlation_token),
            OidcLoginTransaction.consumed_at.is_(None),
            OidcLoginTransaction.expires_at > consumed_at,
        )
        .values(consumed_at=consumed_at)
        .returning(OidcLoginTransaction)
    )
    transaction = db.scalars(statement).one_or_none()
    if transaction is None:
        raise OidcLoginTransactionError("OIDC login transaction is invalid.")
    return ConsumedOidcLogin(
        transaction_id=transaction.id,
        return_path=transaction.return_path,
        nonce_digest=transaction.nonce_digest,
        pkce_verifier_ciphertext=transaction.pkce_verifier_ciphertext,
    )


def decrypt_pkce_verifier(
    settings: Settings, transaction: ConsumedOidcLogin,
) -> str:
    try:
        verifier = _fernet(settings).decrypt(
            transaction.pkce_verifier_ciphertext.encode("ascii")
        ).decode("ascii")
    except (InvalidToken, UnicodeDecodeError, UnicodeEncodeError) as error:
        raise OidcLoginTransactionError(
            "OIDC login transaction is invalid."
        ) from error
    if not _OPAQUE_VALUE.fullmatch(verifier) or len(verifier) > 128:
        raise OidcLoginTransactionError("OIDC login transaction is invalid.")
    return verifier


def oidc_nonce_matches(expected_digest: str, received_nonce: str) -> bool:
    if not received_nonce or not _OPAQUE_VALUE.fullmatch(received_nonce):
        return False
    received_digest = _digest(_NONCE_DIGEST_DOMAIN, received_nonce)
    return hmac.compare_digest(expected_digest, received_digest)
