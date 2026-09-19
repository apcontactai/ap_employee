from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha256
from urllib.parse import urlparse
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.audit.service import record_audit_event
from app.core.config import Settings
from app.domain.models import ExternalHumanIdentity, User


class ExternalIdentityBindingError(ValueError):
    pass


class ExternalIdentityBindingConflictError(ExternalIdentityBindingError):
    pass


@dataclass(frozen=True)
class ExternalIdentityBindingResult:
    identity_id: UUID
    created: bool


def _validate_inputs(settings: Settings, issuer: str, subject: str) -> None:
    if not issuer or not issuer.strip():
        raise ExternalIdentityBindingError("OIDC issuer is required.")
    if issuer != issuer.strip():
        raise ExternalIdentityBindingError("OIDC issuer must not contain surrounding whitespace.")
    if len(issuer) > 512:
        raise ExternalIdentityBindingError("OIDC issuer is too long.")
    if not subject or not subject.strip():
        raise ExternalIdentityBindingError("OIDC subject is required.")
    if len(subject) > 255:
        raise ExternalIdentityBindingError("OIDC subject is too long.")
    if settings.app_environment not in {"development", "testing"}:
        parsed = urlparse(issuer)
        if parsed.scheme.lower() != "https" or not parsed.netloc:
            raise ExternalIdentityBindingError(
                "OIDC issuer must be an absolute HTTPS URL outside development/testing."
            )


def _subject_fingerprint(issuer: str, subject: str) -> str:
    evidence = f"ap-employee:oidc-subject:v1\0{issuer}\0{subject}".encode("utf-8")
    return sha256(evidence).hexdigest()


def _existing_binding(
    db: Session, *, issuer: str, subject: str,
) -> ExternalHumanIdentity | None:
    return db.scalar(select(ExternalHumanIdentity).where(
        ExternalHumanIdentity.issuer == issuer,
        ExternalHumanIdentity.subject == subject,
    ))


def _resolve_existing(
    binding: ExternalHumanIdentity, *, user_id: UUID,
) -> ExternalIdentityBindingResult:
    if binding.user_id != user_id:
        raise ExternalIdentityBindingConflictError(
            "External identity is already bound to a different local user."
        )
    return ExternalIdentityBindingResult(identity_id=binding.id, created=False)


def bind_external_human_identity(
    db: Session,
    settings: Settings,
    *,
    user_id: UUID,
    issuer: str,
    subject: str,
) -> ExternalIdentityBindingResult:
    """Bind an exact OIDC identity to an existing user; caller commits."""

    _validate_inputs(settings, issuer, subject)
    user = db.get(User, user_id)
    if user is None:
        raise ExternalIdentityBindingError("Target local user does not exist.")

    existing = _existing_binding(db, issuer=issuer, subject=subject)
    if existing is not None:
        return _resolve_existing(existing, user_id=user_id)

    binding = ExternalHumanIdentity(user_id=user_id, issuer=issuer, subject=subject)
    try:
        with db.begin_nested():
            db.add(binding)
            db.flush()
            # AuditEvent is organization-partitioned today. The required legacy
            # organization association locates this evidence only; it grants no
            # membership or authority.
            record_audit_event(
                db,
                organization_id=user.organization_id,
                actor_user_id=None,
                event_type="identity.external_human_identity_bound",
                entity_type="external_human_identity",
                entity_id=binding.id,
                metadata={
                    "target_user_id": str(user_id),
                    "issuer": issuer,
                    "subject_fingerprint_sha256": _subject_fingerprint(issuer, subject),
                    "binding_created": True,
                    "mechanism": "explicit_cli_command",
                },
            )
            db.flush()
    except IntegrityError:
        # A concurrent binder may have won the unique (issuer, subject) race.
        # The savepoint rolled back this attempt, so resolving the winner cannot
        # silently move or partially create an identity.
        existing = _existing_binding(db, issuer=issuer, subject=subject)
        if existing is not None:
            return _resolve_existing(existing, user_id=user_id)
        raise ExternalIdentityBindingError(
            "External identity binding could not be created safely."
        ) from None

    return ExternalIdentityBindingResult(identity_id=binding.id, created=True)
