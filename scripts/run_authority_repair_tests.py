"""Fresh sanitized test process; all seven live test identities required first."""
import os
from contextlib import nullcontext
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def test_environment(values):
    from app.db.migration_target import TEST_ROLES, checked_url
    for name, role in TEST_ROLES.items():
        checked_url(values.get(name, ""), database="ap_employee_test", port=5433, role=role)
    allowed = {"PATH", "PATHEXT", "SYSTEMROOT", "WINDIR", "COMSPEC", "TEMP", "TMP",
               "USERPROFILE", "HOME", "APPDATA", "LOCALAPPDATA", "WSLENV", "WSL_DISTRO_NAME",
               "DOCUMENT_UNDERSTANDING_TESSERACT", "DOCUMENT_UNDERSTANDING_TESSDATA",
               "DOCUMENT_UNDERSTANDING_WSL_DISTRIBUTION"}
    clean = {key: value for key, value in values.items() if key.upper() in allowed or key.startswith("TEST_")}
    clean.update(APP_ENVIRONMENT="testing", DATABASE_URL=values["TEST_RUNTIME_DATABASE_URL"],
                 MIGRATION_DATABASE_URL=values["TEST_DATABASE_URL"], MIGRATION_TARGET_MODE="TEST",
                 PYTHONDONTWRITEBYTECODE="1", PYTHONPATH=str(ROOT))
    return clean


def main():
    from app.db.migration_target import MigrationTargetError, verify_test_identities
    try:
        environment = test_environment(os.environ)
        verify_test_identities(environment)
    except MigrationTargetError as error:
        print(str(error), file=sys.stderr)
        return 2
    arguments = sys.argv[1:]
    real_security = "--real-security" in arguments
    arguments = [arg for arg in arguments if arg != "--real-security"]
    arguments = arguments or ["tests/test_migration_target.py", "tests/test_review_runtime_authority_postgresql.py", "-q", "--tb=short"]
    if real_security:
        from scripts.run_document_security_integrations import services
        resources = services()
    else:
        resources = nullcontext()
    with resources:
        # Only TEST_* peer configuration from the isolated service harness is
        # added. The application and migration targets stay fixed in the child.
        environment = test_environment(os.environ)
        return subprocess.call([sys.executable, "-B", "-m", "pytest", *arguments], cwd=ROOT, env=environment)


if __name__ == "__main__":
    raise SystemExit(main())
