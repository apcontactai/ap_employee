"""Fixed parser child: no settings, database, network or input-selected limits."""

import json
from pathlib import Path
import socket
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from app.understanding import limits

limits.MAX_MEMORY = 512 * 1024 * 1024
limits.CPU_SECONDS = 8


def parse_owned(root):
    try:
        limits._resource_limits()
    except Exception:
        (root / "result.json").write_text('{"error":"PARSER_UNAVAILABLE"}')
        return

    def forbidden(*args, **kwargs):
        raise RuntimeError("MIME_NETWORK_FORBIDDEN")

    socket.socket.connect = forbidden
    socket.create_connection = forbidden
    from app.email_ingress.mime_core import parse, MimeFailure

    try:
        result = parse((root / "source").read_bytes(), root)
    except MimeFailure as error:
        result = {"error": str(error)}
    except MemoryError:
        result = {"error": "EMAIL_LIMIT"}
    (root / "result.json").write_text(
        json.dumps(result, ensure_ascii=True), encoding="utf-8"
    )


def main():
    from app.email_ingress.spool import lease

    # Parent and parser both hold shared leases. A parent hard-exit must not let
    # a cleanup process remove files while the parser child still uses them.
    root = Path(sys.argv[1])
    with lease(root, expected_nonce=sys.argv[2], expected_identity=sys.argv[3]) as pinned:
        parse_owned(pinned)


if __name__ == "__main__":
    main()
