"""Explicit isolated test cluster only; never loads the primary application URL."""
import os
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def main():
    from dotenv import dotenv_values
    values = dotenv_values(Path.home() / ".codex/.env")
    # All seven identities are validated read-only before pytest can mutate.
    from tests.test_m4_intake_postgresql import ROLES, safe_urls
    for key in ROLES:
        if values.get(key):
            os.environ[key] = values[key]
    safe_urls()
    import pytest
    arguments = sys.argv[1:]
    real_security = "--real-security" in arguments
    arguments = [arg for arg in arguments if arg != "--real-security"]
    arguments = arguments or ["tests/test_m4_document_review_contract.py", "tests/test_m4_document_review_postgresql.py", "-q", "--tb=short"]
    if real_security:
        from scripts.run_document_security_integrations import services
        with services():
            return pytest.main(arguments)
    return pytest.main(arguments)


if __name__ == "__main__":
    raise SystemExit(main())
