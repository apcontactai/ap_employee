"""Private ephemeral parser spool, then the canonical structural validator."""

from contextlib import contextmanager
import json
import os
from pathlib import Path
import subprocess
import sys

from app.email_ingress.mime_core import RAW_LIMIT, MimeFailure
from app.email_ingress.spool import generation, owned_spool
from app.services.intake import UploadInput, IntakeError, prepare_uploads, safe_filename


@contextmanager
def parse_message(source, settings, *, authentication=None):
    with owned_spool() as root:
        with (root / "source").open("wb") as output:
            size = 0
            while True:
                chunk = source.read(65536)
                if not chunk:
                    break
                size += len(chunk)
                if size > RAW_LIMIT:
                    raise MimeFailure("EMAIL_LIMIT")
                output.write(chunk)
        env = {
            k: v
            for k, v in os.environ.items()
            if k.upper() in ("SYSTEMROOT", "WINDIR", "TEMP", "TMP", "PATH")
        }
        env["PYTHONIOENCODING"] = "utf-8"
        try:
            result = subprocess.run(
                [
                    sys.executable,
                    "-I",
                    "-B",
                    str(Path(__file__).with_name("mime_runner.py")),
                    str(root),
                    generation(root),
                    root.identity,
                ],
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=10,
            )
        except subprocess.TimeoutExpired:
            raise MimeFailure("EMAIL_LIMIT") from None
        path = root / "result.json"
        if result.returncode or not path.exists():
            raise MimeFailure("EMAIL_LIMIT")
        if path.stat().st_size > 1024 * 1024:
            raise MimeFailure("EMAIL_LIMIT")
        plan = json.loads(path.read_text(encoding="utf-8"))
        if "error" in plan:
            raise MimeFailure(plan["error"])
        plan["context"]["authentication"] = authentication or {
            "trust": "UNAVAILABLE",
            "source": "IMAP",
            "spf": None,
            "dkim": None,
            "dmarc": None,
        }
        streams = []
        inputs = []
        try:
            for part in plan["parts"]:
                part["filename"] = safe_filename(part["filename"])
                if part["disposition"] != "SELECTED":
                    continue
                path = root / ("candidate_" + str(part["candidate_ordinal"]))
                # The flat file capability binds IO to the live directory
                # object; it never resolves a reusable/fd-number pathname.
                require_path = path.is_file()
                if not require_path:
                    raise MimeFailure("MALFORMED_MIME")
                stream = path.open("rb")
                streams.append(stream)
                try:
                    prepared = prepare_uploads(
                        [
                            UploadInput(
                                part["filename"], part["claimed_content_type"], stream
                            )
                        ],
                        settings,
                    )
                    for item in prepared:
                        item.source.close()
                except IntakeError as error:
                    if str(error) == "INTAKE_VALIDATION_UNAVAILABLE":
                        raise MimeFailure("PARSER_UNAVAILABLE") from None
                    part["disposition"] = str(error)
                    part["candidate_ordinal"] = None
                    continue
                stream.seek(0)
                part["candidate_ordinal"] = len(inputs) + 1
                inputs.append(
                    UploadInput(part["filename"], part["claimed_content_type"], stream)
                )
            yield plan, inputs
        finally:
            for stream in streams:
                stream.close()
