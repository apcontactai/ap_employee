from __future__ import with_statement

from logging.config import fileConfig

from alembic import context


config = context.config
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

def run_migrations_offline() -> None:
    # SQL generation cannot connect or mutate. Preserve the established offline
    # rendering interface; online authority never reads cached Settings.
    from app.core.config import get_settings
    from app.db.base import Base
    from app.domain import models  # noqa: F401
    context.configure(
        url=get_settings().require_migration_database_url(),
        target_metadata=Base.metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        compare_type=True,
    )

    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    from app.db.migration_target import MigrationTarget, run_online_migrations
    target = MigrationTarget.from_environment()
    target.assert_destination(context.get_revision_argument())
    from app.db.base import Base
    from app.domain import models  # noqa: F401
    run_online_migrations(target, context, Base.metadata)


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
