"""Channel-test entry point through the accepted fresh TEST boundary."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def main():
    if len(sys.argv) == 1:
        print(
            "Supply a focused Slice 5 test selection; see docs/M4_INTAKE_CHANNEL_OPERATIONS.md.",
            file=sys.stderr,
        )
        return 2
    # Validate all seven identities and fix the target before a fresh pytest
    # process can import application settings, sessions or migration fixtures.
    from scripts.run_authority_repair_tests import main as guarded_main

    return guarded_main()


if __name__ == "__main__":
    raise SystemExit(main())
