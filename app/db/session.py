from __future__ import annotations

from collections.abc import Generator
from uuid import UUID

from sqlalchemy import create_engine, event, text
from sqlalchemy.engine import Connection, make_url
from sqlalchemy.orm import Session, SessionTransaction, sessionmaker

from app.core.config import get_settings


settings = get_settings()
engine = create_engine(settings.database_url, pool_pre_ping=True)
SessionLocal = sessionmaker(bind=engine, autocommit=False, autoflush=False, expire_on_commit=False)


_TENANT_SETTING = "app.current_organization_id"
_VALIDATED_TENANT_SESSION_KEY = "validated_tenant_organization_id"
_VALIDATED_WORKER_SESSION_KEY = "validated_worker_service_identity_id"
_SET_TRANSACTION_TENANT = text(
    "SELECT set_config(:setting_name, :organization_id, true)"
)
_WORKER_IDENTITY = text(
    "SELECT id, organization_id FROM service_identities "
    "WHERE database_role_name = session_user AND status = 'ACTIVE' "
    "AND purpose = 'AP_WORK_ITEM_STEP'"
)
_IS_WORKER_PRINCIPAL = text(
    "SELECT EXISTS (SELECT 1 FROM pg_roles g JOIN pg_auth_members m "
    "ON m.roleid=g.oid JOIN pg_roles u ON u.oid=m.member "
    "WHERE g.rolname='ap_employee_worker' AND u.rolname=session_user)"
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


def _verified_worker_assignment(connection: Connection) -> tuple[UUID, UUID]:
    if connection.dialect.name != "postgresql":
        raise TenantContextBindingError("Worker tenant binding requires PostgreSQL.")
    if not connection.scalar(_IS_WORKER_PRINCIPAL):
        raise TenantContextBindingError("Worker database role is required.")
    row = connection.execute(_WORKER_IDENTITY).one_or_none()
    if row is None:
        raise TenantContextBindingError("Configured worker assignment is unavailable.")
    return row.id, row.organization_id


@event.listens_for(Session, "after_begin")
def _restore_validated_tenant_for_new_transaction(
    session: Session, transaction: SessionTransaction, connection: Connection,
) -> None:
    """Reapply trusted request authority after an in-request commit/rollback.

    PostgreSQL's setting remains transaction-local.  Session metadata only
    remembers which already-validated organization a request may re-establish;
    it is never copied to a pooled connection or another Session.

    Only an outer transaction needs SET LOCAL restored. A savepoint inherits
    its transaction's current restriction, which must not be broadened here.
    Worker assignment checks still apply to both transaction kinds.
    """

    organization_id = session.info.get(_VALIDATED_TENANT_SESSION_KEY)
    if organization_id is not None:
        worker_identity_id = session.info.get(_VALIDATED_WORKER_SESSION_KEY)
        if worker_identity_id is not None:
            if _verified_worker_assignment(connection) != (
                worker_identity_id, organization_id
            ):
                raise TenantContextBindingError("Worker assignment changed.")
        if not transaction.nested:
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

    connection = session.connection()
    if (connection.dialect.name == "postgresql" and
            connection.scalar(_IS_WORKER_PRINCIPAL)):
        raise TenantContextBindingError(
            "Worker authority requires configured service-identity bootstrap."
        )

    existing = session.info.get(_VALIDATED_TENANT_SESSION_KEY)
    if existing is not None and existing != organization_id:
        raise TenantContextBindingError(
            "A database session cannot switch validated tenant authority."
        )

    session.info[_VALIDATED_TENANT_SESSION_KEY] = organization_id
    if session.in_transaction():
        _apply_transaction_tenant(connection, organization_id)


def validated_tenant_context(session: Session) -> UUID | None:
    """Return request-local trusted tenant metadata for diagnostics/tests."""

    value = session.info.get(_VALIDATED_TENANT_SESSION_KEY)
    return value if isinstance(value, UUID) else None


def bind_configured_worker_context(session: Session) -> UUID:
    """Validate a deployment-assigned service identity before tenant RLS binding.

    The supplied Session must use the dedicated worker database credential. A
    worker Session cannot inherit or replace human tenant authority.
    """

    worker_url, expected_identity, expected_organization = (
        get_settings().require_worker_configuration()
    )
    existing_tenant = session.info.get(_VALIDATED_TENANT_SESSION_KEY)
    existing_worker = session.info.get(_VALIDATED_WORKER_SESSION_KEY)
    if existing_tenant is not None and existing_worker is None:
        raise TenantContextBindingError("A human tenant Session cannot become a worker Session.")

    connection = session.connection()
    configured_url = make_url(worker_url)
    actual_url = connection.engine.url
    if (connection.scalar(text("SELECT current_database()")) != configured_url.database
        or connection.scalar(text("SELECT session_user")) != configured_url.username
        or (actual_url.host, actual_url.port, actual_url.username)
        != (configured_url.host, configured_url.port, configured_url.username)):
        raise TenantContextBindingError("Worker Session database does not match configuration.")
    identity_id, organization_id = _verified_worker_assignment(connection)
    if (identity_id, organization_id) != (expected_identity, expected_organization):
        raise TenantContextBindingError("Worker deployment assignment does not match database.")
    if existing_tenant is not None and (
        existing_tenant != organization_id or existing_worker != identity_id
    ):
        raise TenantContextBindingError("A worker Session cannot switch tenant or identity.")
    _apply_transaction_tenant(connection, organization_id)
    session.info[_VALIDATED_WORKER_SESSION_KEY] = identity_id
    session.info[_VALIDATED_TENANT_SESSION_KEY] = organization_id
    return organization_id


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
