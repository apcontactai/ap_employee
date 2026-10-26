"""Required real OCR + isolated PostgreSQL Slice 3 selection. No primary defaults."""
import os
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))


def main():
    from dotenv import dotenv_values
    from tests.test_m4_intake_postgresql import safe_urls,ROLES
    values=dotenv_values(Path.home()/'.codex/.env')
    for key in ROLES:
        if values.get(key):os.environ[key]=values[key]
    safe_urls()
    from app.understanding.local import LocalSettings
    LocalSettings().command()  # Explicit operator paths; no invented provider.
    import pytest
    return pytest.main(['tests/test_m4_understanding_layout.py','tests/test_m4_understanding_layout_real.py',
        'tests/test_m4_understanding_provider.py','tests/test_m4_understanding_postgresql.py',
        '-q','--tb=short'])


if __name__=='__main__':
    try:raise SystemExit(main())
    except Exception:
        print('DOCUMENT_UNDERSTANDING_TEST_PREREQUISITE_INVALID',file=sys.stderr)
        raise SystemExit(1) from None
