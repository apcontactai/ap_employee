from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import hmac
import secrets
from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.audit.service import record_audit_event
from app.core.config import Settings
from app.domain.models import BrowserSession, User


_SESSION_DIGEST_DOMAIN = b"ap-employee:browser-session:v1\0"
_CSRF_DIGEST_DOMAIN = b"ap-employee:browser-session-csrf:v1\0"


class BrowserSessionError(ValueError):
    pass


class BrowserSessionAuthenticationError(BrowserSessionError):
    pass


@dataclass(frozen=True)
class CreatedBrowserSession:
    session_id: UUID
    user_id: UUID
    expires_at: datetime
    raw_token: str = field(repr=False)


@dataclass(frozen=True)
class IssuedCsrfToken:
    raw_token: str = field(repr=False)


def digest_browser_session_token(raw_token: str) -> str:
    return sha256(_SESSION_DIGEST_DOMAIN + raw_token.encode("utf-8")).hexdigest()


def _digest_csrf_token(raw_token: str) -> str:
    return sha256(_CSRF_DIGEST_DOMAIN + raw_token.encode("utf-8")).hexdigest()


def _utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _now_utc() -> datetime:
    return datetime.now(timezone.utc)


def create_browser_session(
    db: Session,
    settings: Settings,
    *,
    user_id: UUID,
    now: datetime | None = None,
    audit_mechanism: str = "server_managed_opaque_session",
) -> CreatedBrowserSession:
    """Create a session for an existing local user; the HTTP boundary sets the cookie."""

    user = db.get(User, user_id)
    if user is None:
        raise BrowserSessionError("Target local user does not exist.")
    if audit_mechanism not in {
        "server_managed_opaque_session",
        "oidc_authorization_code_pkce",
        "development_browser_login",
    }:
        raise BrowserSessionError("Browser session mechanism is invalid.")

    created_at = _utc(now or _now_utc())
    expires_at = created_at + timedelta(seconds=settings.browser_session_lifetime_seconds)
    raw_token = secrets.token_urlsafe(48)
    browser_session = BrowserSession(
        user_id=user.id,
        token_digest=digest_browser_session_token(raw_token),
        created_at=created_at,
        expires_at=expires_at,
    )

    with db.begin_nested():
        db.add(browser_session)
        db.flush()
        # AuditEvent is organization-partitioned today. The required legacy
        # association locates this evidence only; it grants no authority.
        record_audit_event(
            db,
            organization_id=user.organization_id,
            actor_user_id=user.id,
            event_type="authentication.browser_session_created",
            entity_type="browser_session",
            entity_id=browser_session.id,
            metadata={
                "user_id": str(user.id),
                "expires_at": expires_at.isoformat(),
                "mechanism": audit_mechanism,
            },
        )
        db.flush()

    return CreatedBrowserSession(
        session_id=browser_session.id,
        user_id=user.id,
        expires_at=expires_at,
        raw_token=raw_token,
    )


def get_browser_session_by_token(
    db: Session, raw_token: str,
) -> BrowserSession | None:
    if not raw_token:
        return None
    return db.scalar(select(BrowserSession).where(
        BrowserSession.token_digest == digest_browser_session_token(raw_token)
    ))


def browser_session_is_active(
    browser_session: BrowserSession, *, now: datetime | None = None,
) -> bool:
    current = _utc(now or _now_utc())
    return (
        browser_session.revoked_at is None
        and _utc(browser_session.expires_at) > current
    )


def authenticate_browser_session(
    db: Session,
    raw_token: str,
    *,
    now: datetime | None = None,
) -> BrowserSession:
    if not raw_token:
        raise BrowserSessionAuthenticationError("Browser session is invalid.")
    browser_session = db.scalar(
        select(BrowserSession)
        .join(User, User.id == BrowserSession.user_id)
        .where(BrowserSession.token_digest == digest_browser_session_token(raw_token))
    )
    if browser_session is None or not browser_session_is_active(browser_session, now=now):
        raise BrowserSessionAuthenticationError("Browser session is invalid.")
    return browser_session


def issue_csrf_token(
    db: Session,
    *,
    session_id: UUID,
    now: datetime | None = None,
) -> IssuedCsrfToken:
    browser_session = db.scalar(
        select(BrowserSession)
        .join(User, User.id == BrowserSession.user_id)
        .where(BrowserSession.id == session_id)
    )
    if browser_session is None or not browser_session_is_active(browser_session, now=now):
        raise BrowserSessionAuthenticationError("Browser session is invalid.")
    raw_token = secrets.token_urlsafe(32)
    browser_session.csrf_token_digest = _digest_csrf_token(raw_token)
    db.flush()
    return IssuedCsrfToken(raw_token=raw_token)


def csrf_token_matches(browser_session: BrowserSession, candidate: str | None) -> bool:
    if not candidate or browser_session.csrf_token_digest is None:
        return False
    candidate_digest = _digest_csrf_token(candidate)
    return hmac.compare_digest(browser_session.csrf_token_digest, candidate_digest)


def revoke_browser_session(
    db: Session,
    browser_session: BrowserSession,
    *,
    now: datetime | None = None,
) -> bool:
    """Revoke exactly one session and stage its audit event; caller commits."""

    user = db.get(User, browser_session.user_id)
    if user is None:
        raise BrowserSessionError("Session user does not exist.")
    revoked_at = _utc(now or _now_utc())
    if revoked_at < _utc(browser_session.created_at):
        revoked_at = _utc(browser_session.created_at)

    with db.begin_nested():
        result = db.execute(
            update(BrowserSession)
            .where(
                BrowserSession.id == browser_session.id,
                BrowserSession.revoked_at.is_(None),
            )
            .values(revoked_at=revoked_at)
            .execution_options(synchronize_session="fetch")
        )
        if result.rowcount != 1:
            return False
        record_audit_event(
            db,
            organization_id=user.organization_id,
            actor_user_id=user.id,
            event_type="authentication.browser_session_revoked",
            entity_type="browser_session",
            entity_id=browser_session.id,
            metadata={
                "user_id": str(user.id),
                "reason": "logout",
            },
        )
        db.flush()
    return True
