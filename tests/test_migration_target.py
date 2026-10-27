"""No migration or database connection: fake physical-connection protocol tests."""
from contextlib import contextmanager
from types import SimpleNamespace
import runpy

from alembic.config import Config
import pytest

from app.db.migration_target import MigrationTarget, MigrationTargetError, run_online_migrations

TEST_URL = "postgresql+psycopg://ap_employee_migration@localhost:5433/ap_employee_test"
PRIMARY_URL = "postgresql+psycopg://ap_employee_migration@localhost:5432/ap_employee"


def environment(**changes):
    return {"MIGRATION_TARGET_MODE": "TEST", "MIGRATION_DATABASE_URL": TEST_URL, **changes}


@pytest.mark.parametrize("mode", [None, "", "test", "INVALID"])
def test_explicit_mode_required(mode):
    values = environment()
    if mode is None:
        values.pop("MIGRATION_TARGET_MODE")
    else:
        values["MIGRATION_TARGET_MODE"] = mode
    with pytest.raises(MigrationTargetError, match="MODE_REQUIRED"):
        MigrationTarget.from_environment(values)


@pytest.mark.parametrize("url", [PRIMARY_URL, TEST_URL.replace("5433", "5432"),
    TEST_URL.replace("ap_employee_test", "ap_employee"), TEST_URL.replace("localhost", "remote.invalid"),
    TEST_URL.replace("ap_employee_migration@", "postgres@"), TEST_URL + "?service=unexpected"])
def test_test_mode_rejects_unsafe_url_without_connecting(url):
    with pytest.raises(MigrationTargetError, match="URL_REJECTED"):
        MigrationTarget.from_environment(environment(MIGRATION_DATABASE_URL=url))


def test_no_url_fallback():
    with pytest.raises(MigrationTargetError, match="NO_FALLBACK"):
        MigrationTarget.from_environment({"MIGRATION_TARGET_MODE": "TEST", "DATABASE_URL": TEST_URL})


@pytest.mark.parametrize("mode", [None, "INVALID"])
def test_mutating_alembic_command_without_valid_mode_never_opens_connection(monkeypatch, mode):
    from alembic import command
    import app.db.migration_target as guard
    monkeypatch.setenv("MIGRATION_DATABASE_URL", TEST_URL)
    if mode is None:
        monkeypatch.delenv("MIGRATION_TARGET_MODE", raising=False)
    else:
        monkeypatch.setenv("MIGRATION_TARGET_MODE", mode)
    def forbidden(*args, **kwargs):
        pytest.fail("Migration engine must not be reached")
    monkeypatch.setattr(guard, "run_online_migrations", forbidden)
    with pytest.raises(MigrationTargetError, match="MODE_REQUIRED"):
        command.upgrade(Config("alembic.ini"), "0032_review_runtime_authority")


def primary_environment():
    return environment(MIGRATION_TARGET_MODE="PRIMARY", MIGRATION_DATABASE_URL=PRIMARY_URL,
        MIGRATION_EXPECTED_REVISION="0031_trusted_review_promotion",
        MIGRATION_DESTINATION_REVISION="0032_review_runtime_authority")


def test_primary_requires_deliberate_bound_confirmation_without_connecting():
    values = primary_environment()
    with pytest.raises(MigrationTargetError, match="CONFIRMATION_REQUIRED"):
        MigrationTarget.from_environment(values)
    values["MIGRATION_PRIMARY_CONFIRMATION"] = "PRIMARY|localhost|5432|ap_employee|ap_employee_migration|0031_trusted_review_promotion|0032_review_runtime_authority"
    target = MigrationTarget.from_environment(values)
    target.assert_destination("0032_review_runtime_authority")
    with pytest.raises(MigrationTargetError, match="DESTINATION_MISMATCH"):
        target.assert_destination("head")
    values["MIGRATION_EXPECTED_REVISION"] = "0030_document_understanding"
    with pytest.raises(MigrationTargetError, match="CONFIRMATION_REQUIRED"):
        MigrationTarget.from_environment(values)


class FakeResult:
    def __init__(self, row): self.row = row
    def one(self): return self.row


class FakeConnection:
    dialect = SimpleNamespace(name="postgresql")
    def __init__(self, events, *, actual_port=5433, actual_database="ap_employee_test", readonly="on", reconnect=False,
                 version="170011", encoding="UTF8", host="::1", role="ap_employee_migration"):
        self.events, self.port, self.database, self.readonly = events, actual_port, actual_database, readonly
        self.version, self.encoding, self.host, self.role = version, encoding, host, role
        self.connection = SimpleNamespace(driver_connection=object())
        self.transactions, self.reconnect = 0, reconnect

    @contextmanager
    def begin(self):
        self.transactions += 1
        self.events.append("transaction")
        if self.reconnect and self.transactions == 2:
            self.connection.driver_connection = object()
        yield

    def exec_driver_sql(self, sql): self.events.append(sql)
    def scalar(self, sql):
        assert str(sql) == "SHOW transaction_read_only"
        self.events.append("readonly_verified")
        return self.readonly
    def execute(self, sql):
        assert "current_database()" in str(sql)
        self.events.append("physical_identity")
        return FakeResult((self.database, self.role, self.role, self.port, self.version, self.encoding, self.host, 42))


def fixture_engine(events, **connection_options):
    connection = FakeConnection(events, **connection_options)
    class Engine:
        @contextmanager
        def connect(self): yield connection
        def dispose(self): events.append("disposed")
    return Engine()


def fake_context(events):
    @contextmanager
    def transaction(): yield
    return SimpleNamespace(configure=lambda **kw: events.append(("configured", kw["connection"])),
                           begin_transaction=transaction, run_migrations=lambda: events.append("migration_hook"))


def test_own_connection_verified_before_any_hook_or_writable_transaction():
    events = []
    engine = fixture_engine(events)
    def factory(url, **kw):
        assert url.database == "ap_employee_test" and url.port == 5433
        assert "default_transaction_read_only=on" in kw["connect_args"]["options"]
        return engine
    run_online_migrations(MigrationTarget.from_environment(environment()), fake_context(events), None, engine_factory=factory)
    assert events.index("physical_identity") < events.index("SET TRANSACTION READ WRITE") < events.index("migration_hook")


@pytest.mark.parametrize("options", [dict(actual_port=5432), dict(actual_database="ap_employee"), dict(readonly="off"), dict(reconnect=True),
    dict(version="170010"), dict(version="180000"), dict(encoding="LATIN1"), dict(host="192.0.2.1"), dict(role="postgres")])
def test_actual_connection_mismatch_or_reconnect_aborts_before_ddl(options):
    events = []
    with pytest.raises(MigrationTargetError):
        run_online_migrations(MigrationTarget.from_environment(environment()), fake_context(events), None,
                              engine_factory=lambda *a, **k: fixture_engine(events, **options))
    assert "SET TRANSACTION READ WRITE" not in events and "migration_hook" not in events


def test_exact_cached_primary_settings_incident_cannot_steer_alembic(monkeypatch):
    from alembic import context
    from app.core.config import get_settings
    import app.db.session as sessions
    import app.db.migration_target as guard
    monkeypatch.setenv("DATABASE_URL", PRIMARY_URL.replace("ap_employee_migration@", "ap_employee_user@"))
    monkeypatch.setenv("MIGRATION_DATABASE_URL", PRIMARY_URL)
    get_settings.cache_clear()
    cached = get_settings()
    monkeypatch.setattr(sessions, "settings", cached)
    assert "5432/ap_employee" in cached.require_migration_database_url()
    monkeypatch.setenv("MIGRATION_DATABASE_URL", TEST_URL)
    monkeypatch.setenv("DATABASE_URL", TEST_URL.replace("ap_employee_migration@", "ap_employee_user@"))
    monkeypatch.setenv("MIGRATION_TARGET_MODE", "TEST")
    assert get_settings() is cached  # Intentionally do not clear after override.
    assert "5432/ap_employee" in cached.database_url
    events = []
    target_urls = []
    real_run = guard.run_online_migrations
    def guarded_run(target, ctx, metadata):
        target_urls.append((target.url.port, target.url.database))
        return real_run(target, fake_context(events), metadata,
                        engine_factory=lambda *a, **k: fixture_engine(events, actual_port=5432, actual_database="ap_employee"))
    monkeypatch.setattr(guard, "run_online_migrations", guarded_run)
    monkeypatch.setattr(context, "config", Config(), raising=False)
    monkeypatch.setattr(context, "is_offline_mode", lambda: False)
    monkeypatch.setattr(context, "get_revision_argument", lambda: "0031_trusted_review_promotion")
    try:
        with pytest.raises(MigrationTargetError, match="CONNECTED_IDENTITY_REJECTED"):
            runpy.run_path("alembic/env.py")
        assert target_urls == [(5433, "ap_employee_test")]
        assert "migration_hook" not in events and "SET TRANSACTION READ WRITE" not in events
    finally:
        get_settings.cache_clear()


def test_sanitized_subprocess_environment_discards_primary_and_cached_configuration():
    from scripts.run_authority_repair_tests import test_environment as build
    from app.db.migration_target import TEST_ROLES
    values = {name: TEST_URL.replace("ap_employee_migration@", role + "@") for name, role in TEST_ROLES.items()}
    values.update(MIGRATION_DATABASE_URL=PRIMARY_URL, DATABASE_URL=PRIMARY_URL,
                  MIGRATION_TARGET_MODE="PRIMARY", MIGRATION_PRIMARY_CONFIRMATION="unrelated", PRIVATE_SECRET="must not propagate")
    clean = build(values)
    assert clean["MIGRATION_TARGET_MODE"] == "TEST" and clean["MIGRATION_DATABASE_URL"] == TEST_URL
    assert "PRIVATE_SECRET" not in clean and "MIGRATION_PRIMARY_CONFIRMATION" not in clean


@pytest.mark.parametrize("revisions", [[], ["0030_document_understanding"],
    ["0031_trusted_review_promotion", "0030_document_understanding"], ["0031_trusted_review_promotion"]])
def test_primary_physical_start_revision_guard_with_fakes_only(revisions):
    values = primary_environment()
    values["MIGRATION_PRIMARY_CONFIRMATION"] = "PRIMARY|localhost|5432|ap_employee|ap_employee_migration|0031_trusted_review_promotion|0032_review_runtime_authority"
    target = MigrationTarget.from_environment(values)
    class Connection(FakeConnection):
        def scalar(self, sql):
            if str(sql).startswith("SELECT to_regclass"):
                return bool(revisions)
            return super().scalar(sql)
        def execute(self, sql):
            if str(sql).startswith("SELECT version_num"):
                return SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: revisions))
            return super().execute(sql)
    connection = Connection([], actual_port=5432, actual_database="ap_employee")
    if revisions == ["0031_trusted_review_promotion"]:
        assert target.verify_connection(connection) == 42
    else:
        with pytest.raises(MigrationTargetError, match="START_REVISION_MISMATCH"):
            target.verify_connection(connection)
