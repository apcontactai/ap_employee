"""Explicit migration authority, independent of cached application settings.

No dotenv loading, runtime URL fallback, engine or application import belongs here.
Errors contain controlled codes only: never a URL or driver diagnostic.
"""
from dataclasses import dataclass
import os
import re
from typing import Mapping

from sqlalchemy import text
from sqlalchemy.engine import make_url


class MigrationTargetError(RuntimeError):
    pass


LOOPBACK = {"localhost", "127.0.0.1", "::1"}
MIGRATION_ROLE = "ap_employee_migration"
TEST_ROLES = {
    "TEST_DATABASE_URL": MIGRATION_ROLE,
    "TEST_RUNTIME_DATABASE_URL": "ap_employee_user",
    "TEST_WORKER_A_DATABASE_URL": "ap_employee_worker_test_a",
    "TEST_WORKER_A2_DATABASE_URL": "ap_employee_worker_test_a2",
    "TEST_WORKER_B_DATABASE_URL": "ap_employee_worker_test_b",
    "TEST_WORKER_UNMAPPED_DATABASE_URL": "ap_employee_worker_test_unmapped",
    "TEST_ADMIN_DATABASE_URL": "postgres",
}


def checked_url(raw: str, *, database: str, port: int, role: str):
    try:
        url = make_url(raw)
        # Disallow URL-level libpq options/service indirection. Connections below
        # supply their own fixed options and verify the actual server identity.
        valid = (url.drivername == "postgresql+psycopg" and url.host in LOOPBACK
                 and (url.database, url.port, url.username) == (database, port, role)
                 and not url.query)
    except Exception:
        valid = False
    if not valid:
        raise MigrationTargetError("MIGRATION_TARGET_URL_REJECTED") from None
    return url


@dataclass(frozen=True, repr=False)
class MigrationTarget:
    mode: str
    url: object
    expected_revision: str | None = None
    destination_revision: str | None = None

    @classmethod
    def from_environment(cls, environment: Mapping[str, str] | None = None):
        values = os.environ if environment is None else environment
        mode = values.get("MIGRATION_TARGET_MODE")
        if mode not in {"TEST", "PRIMARY"}:
            raise MigrationTargetError("MIGRATION_TARGET_MODE_REQUIRED")
        raw = values.get("MIGRATION_DATABASE_URL")
        if not raw:
            raise MigrationTargetError("MIGRATION_DATABASE_URL_REQUIRED_NO_FALLBACK")
        url = checked_url(raw, database="ap_employee_test" if mode == "TEST" else "ap_employee",
                          port=5433 if mode == "TEST" else 5432, role=MIGRATION_ROLE)
        if mode == "TEST":
            return cls(mode, url)
        before = values.get("MIGRATION_EXPECTED_REVISION", "")
        after = values.get("MIGRATION_DESTINATION_REVISION", "")
        if not all(re.fullmatch(r"[0-9]{4}_[A-Za-z0-9_]{1,59}", item) for item in (before, after)):
            raise MigrationTargetError("PRIMARY_EXPLICIT_REVISIONS_REQUIRED")
        confirmation = f"PRIMARY|{url.host}|{url.port}|{url.database}|{url.username}|{before}|{after}"
        if values.get("MIGRATION_PRIMARY_CONFIRMATION") != confirmation:
            raise MigrationTargetError("PRIMARY_MIGRATION_CONFIRMATION_REQUIRED")
        return cls(mode, url, before, after)

    def assert_destination(self, destination):
        if self.mode == "PRIMARY" and destination != self.destination_revision:
            raise MigrationTargetError("PRIMARY_MIGRATION_DESTINATION_MISMATCH")

    def verify_connection(self, connection):
        """Read-only gate on Alembic's own connection, before configure/hooks."""
        if connection.dialect.name != "postgresql":
            raise MigrationTargetError("MIGRATION_POSTGRESQL_REQUIRED")
        if connection.scalar(text("SHOW transaction_read_only")) != "on":
            raise MigrationTargetError("MIGRATION_READ_ONLY_PREFLIGHT_REQUIRED")
        actual = connection.execute(text(
            "SELECT current_database(),session_user,current_user,inet_server_port(),"
            "current_setting('server_version_num'),current_setting('server_encoding'),"
            "host(inet_server_addr()),pg_backend_pid()"
        )).one()
        if ((actual[0], actual[1], actual[2], actual[3]) !=
                (self.url.database, MIGRATION_ROLE, MIGRATION_ROLE, self.url.port)
                or not 170011 <= int(actual[4]) < 180000 or actual[5] != "UTF8"
                or actual[6] not in {"127.0.0.1", "::1"}):
            raise MigrationTargetError("MIGRATION_CONNECTED_IDENTITY_REJECTED")
        if self.mode == "PRIMARY":
            present = connection.scalar(text("SELECT to_regclass('public.alembic_version') IS NOT NULL"))
            revisions = connection.execute(text("SELECT version_num FROM public.alembic_version")).scalars().all() if present else []
            if revisions != [self.expected_revision]:
                raise MigrationTargetError("PRIMARY_MIGRATION_START_REVISION_MISMATCH")
        return actual[7]


def run_online_migrations(target, context, metadata, *, engine_factory=None):
    """Only a validated physical connection can enter a writable transaction."""
    from sqlalchemy import create_engine, pool
    factory = engine_factory or create_engine
    engine = factory(target.url, poolclass=pool.NullPool, hide_parameters=True,
        connect_args={"connect_timeout": 5, "application_name": "ap_employee_guarded_migration",
                      "options": "-c default_transaction_read_only=on -c lock_timeout=5000"})
    try:
        with engine.connect() as connection:
            with connection.begin():
                connection.exec_driver_sql("SET TRANSACTION READ ONLY")
                target.verify_connection(connection)
                physical = connection.connection.driver_connection
            # No application/migration hook runs between validation and this
            # transition. Reconnection must never reuse a previous assertion.
            with connection.begin():
                if physical is not connection.connection.driver_connection:
                    raise MigrationTargetError("MIGRATION_PHYSICAL_CONNECTION_CHANGED")
                connection.exec_driver_sql("SET TRANSACTION READ WRITE")
                context.configure(connection=connection, target_metadata=metadata, compare_type=True)
                with context.begin_transaction():
                    context.run_migrations()
    finally:
        engine.dispose()


def verify_test_identities(environment: Mapping[str, str] | None = None):
    """All seven explicit credentials, checked live before test mutations."""
    from sqlalchemy import create_engine
    values = os.environ if environment is None else environment
    urls = {}
    for name, role in TEST_ROLES.items():
        raw = values.get(name)
        if not raw:
            raise MigrationTargetError("TEST_DATABASE_IDENTITIES_REQUIRED")
        urls[name] = checked_url(raw, database="ap_employee_test", port=5433, role=role)
    for name, url in urls.items():
        engine = create_engine(url, hide_parameters=True, connect_args={
            "connect_timeout": 5, "options": "-c default_transaction_read_only=on"})
        try:
            with engine.connect() as connection:
                row = connection.execute(text("SELECT current_database(),session_user,current_user,inet_server_port(),current_setting('server_version_num'),current_setting('server_encoding'),current_setting('transaction_read_only'),host(inet_server_addr())")).one()
                if tuple(row[:7]) != ("ap_employee_test", TEST_ROLES[name], TEST_ROLES[name], 5433, "170011", "UTF8", "on") or row[7] not in {"127.0.0.1", "::1"}:
                    raise MigrationTargetError("TEST_DATABASE_IDENTITY_REJECTED")
        except Exception:
            raise MigrationTargetError("TEST_DATABASE_IDENTITY_VERIFICATION_FAILED") from None
        finally:
            engine.dispose()
    return urls
