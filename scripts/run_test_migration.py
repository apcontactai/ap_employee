"""Run one explicit test migration in a fresh sanitized Alembic subprocess."""
import os
import subprocess
import sys

from run_authority_repair_tests import ROOT, test_environment


def main():
    from app.db.migration_target import MigrationTargetError, verify_test_identities
    if len(sys.argv) != 3 or sys.argv[1] not in {"upgrade", "downgrade"}:
        print("Usage: run_test_migration.py upgrade|downgrade REVISION", file=sys.stderr)
        return 2
    try:
        environment = test_environment(os.environ)
        verify_test_identities(environment)
    except MigrationTargetError as error:
        print(str(error), file=sys.stderr)
        return 2
    return subprocess.call([sys.executable, "-B", "-m", "alembic", sys.argv[1], sys.argv[2]], cwd=ROOT, env=environment)


if __name__ == "__main__":
    raise SystemExit(main())
