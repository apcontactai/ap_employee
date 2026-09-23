from __future__ import annotations

from collections.abc import Generator
from uuid import UUID

from sqlalchemy import create_engine, event, text
from sqlalchemy.engine import Connection
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import get_settings


settings = get_settings()
engine = create_engine(settings.database_url, pool_pre_ping=True)
SessionLocal = sessionmaker(bind=engine, autocommit=False, autoflush=False, expire_on_commit=False)


_TENANT_SETTING = "app.current_organization_id"
_VALIDATED_TENANT_SESSION_KEY = "validated_tenant_organization_id"
_SET_TRANSACTION_TENANT = text(
    "SELECT set_config(:setting_name, :organization_id, true)"
)


class TenantContextBindingError(RuntimeError):
    """The request session attempted to change its validated tenant."""


def _apply_transaction_tenant(connection: Connection, organization_id: UUID) -> None:
    if connection.dialect.name != "postgresql":
        return
    connection.execute(
        _SET_TRANSACTION_TENANT,
        {
            "setting_name": _TENANT_SETTING,
            "organization_id": str(organization_id),
        },
    )


@event.listens_for(Session, "after_begin")
def _restore_validated_tenant_for_new_transaction(
    session: Session, _transaction: object, connection: Connection,
) -> None:
    """Reapply trusted request authority after an in-request commit/rollback.

    PostgreSQL's setting remains transaction-local.  Session metadata only
    remembers which already-validated organization a request may re-establish;
    it is never copied to a pooled connection or another Session.
    """

    organization_id = session.info.get(_VALIDATED_TENANT_SESSION_KEY)
    if organization_id is not None:
        _apply_transaction_tenant(connection, organization_id)


def establish_validated_tenant_context(
    session: Session, organization_id: UUID,
) -> None:
    """Bind server-validated tenant authority to this request Session.

    Callers must first verify authenticated identity and an active server-side
    membership.  A Session cannot switch organizations after authority has
    been established, which prevents accidental mixed-tenant units of work.
    """

    if not isinstance(organization_id, UUID):
        raise TenantContextBindingError("A validated organization UUID is required.")

    existing = session.info.get(_VALIDATED_TENANT_SESSION_KEY)
    if existing is not None and existing != organization_id:
        raise TenantContextBindingError(
            "A database session cannot switch validated tenant authority."
        )

    session.info[_VALIDATED_TENANT_SESSION_KEY] = organization_id
    if session.in_transaction():
        _apply_transaction_tenant(session.connection(), organization_id)


def validated_tenant_context(session: Session) -> UUID | None:
    """Return request-local trusted tenant metadata for diagnostics/tests."""

    value = session.info.get(_VALIDATED_TENANT_SESSION_KEY)
    return value if isinstance(value, UUID) else None


def get_db() -> Generator[Session, None, None]:
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()


def get_audit_db() -> Generator[Session, None, None]:
    """Yield a Session reserved for independently durable audit evidence.

    This is intentionally a distinct FastAPI dependency from ``get_db`` so a
    material authorization denial can roll back its request Session and then
    commit only the audit transaction.
    """

    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()
