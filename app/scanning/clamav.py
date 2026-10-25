"""Bounded clamd INSTREAM protocol; no filenames, shell or raw output escapes."""
import re
from datetime import timezone
from email.utils import parsedate_to_datetime
import socket
import struct
from time import monotonic
from typing import BinaryIO

from app.scanning.base import ScanOutcome, ScanResult


class ClamAVScanner:
    """Use a loopback-only daemon. clamd TCP itself has no authentication/TLS.

    The daemon and its definitions are trusted deployment prerequisites. Never
    send financial bytes to arbitrary caller destinations or a remote plain socket.
    """

    def __init__(self, *, host="127.0.0.1", port=3310, timeout_seconds=30.0,
                 connect_timeout_seconds=3.0, max_bytes=20 * 1024 * 1024):
        if (host not in ("127.0.0.1", "::1") or type(port) is not int or not 1 <= port <= 65535
                or not 0 < connect_timeout_seconds <= 10 or not 0 < timeout_seconds <= 60
                or not 0 < max_bytes <= 20 * 1024 * 1024):
            raise ValueError("SCANNER_CONFIGURATION_INVALID")
        self.address = (host, port)
        self.timeout = timeout_seconds
        self.connect_timeout = connect_timeout_seconds
        self.max_bytes = max_bytes

    @staticmethod
    def _remaining(deadline):
        remaining = deadline - monotonic()
        if remaining <= 0:
            raise TimeoutError
        return remaining

    def _connect(self, deadline):
        return socket.create_connection(self.address, min(self.connect_timeout, self._remaining(deadline)))

    def _send(self, sock, data, deadline):
        sock.settimeout(self._remaining(deadline))
        sock.sendall(data)

    def _response(self, sock, deadline):
        response = bytearray()
        while len(response) <= 512:
            sock.settimeout(self._remaining(deadline))
            part = sock.recv(513 - len(response))
            if not part:
                raise ValueError
            response.extend(part)
            if b"\x00" in part:
                if not response.endswith(b"\x00") or response.count(0) != 1:
                    raise ValueError
                return bytes(response[:-1])
        raise ValueError

    def scan(self, source: BinaryIO) -> ScanResult:
        deadline = monotonic() + self.timeout
        try:
            with self._connect(deadline) as sock:
                self._send(sock, b"zVERSION\x00", deadline)
                version = self._response(sock, deadline)
            # Engine and definition IDs are controlled syntax, never the raw
            # response/date/finding. Missing provenance cannot release a document.
            match = re.fullmatch(rb"ClamAV ([0-9]{1,3}(?:\.[0-9]{1,3}){1,3}(?:[-a-zA-Z0-9.]{0,12})?)/([0-9]{1,20})/([^\x00\r\n]{1,100})", version)
            if not match:
                if version in (b"COMMAND UNAVAILABLE",b"UNKNOWN COMMAND"):
                    return ScanResult(ScanOutcome.INCONCLUSIVE, "SCANNER_PROVENANCE_INVALID")
                return ScanResult(ScanOutcome.TECHNICAL_ERROR,"SCANNER_PROTOCOL_ERROR")
            engine, definitions, raw_time = (v.decode("ascii") for v in match.groups())
            try:
                definition_time = parsedate_to_datetime(raw_time)
                if definition_time.tzinfo is None:definition_time=definition_time.replace(tzinfo=timezone.utc)
                definition_time=definition_time.astimezone(timezone.utc)
            except (ValueError,TypeError,OverflowError):
                return ScanResult(ScanOutcome.INCONCLUSIVE,"SCANNER_PROVENANCE_INVALID")
            with self._connect(deadline) as sock:
                self._send(sock, b"zINSTREAM\x00", deadline)
                size = 0
                while chunk := source.read(64 * 1024):
                    size += len(chunk)
                    if size > self.max_bytes:
                        return ScanResult(ScanOutcome.INCONCLUSIVE, "SCANNER_SIZE_LIMIT", engine_version=engine, definition_version=definitions)
                    self._send(sock, struct.pack("!I", len(chunk)) + chunk, deadline)
                if not size:
                    return ScanResult(ScanOutcome.INCONCLUSIVE, "SCANNER_EMPTY_CONTENT", engine_version=engine, definition_version=definitions)
                self._send(sock, b"\x00\x00\x00\x00", deadline)
                result = self._response(sock, deadline)
            with self._connect(deadline) as sock:
                self._send(sock, b"zVERSION\x00", deadline)
                if self._response(sock, deadline) != version:
                    return ScanResult(ScanOutcome.TECHNICAL_ERROR, "SCANNER_DEFINITIONS_CHANGED")
            if result == b"stream: OK":
                return ScanResult(ScanOutcome.CLEAN, "POLICY_ACCEPTED", engine_version=engine, definition_version=definitions,definition_time=definition_time)
            if re.fullmatch(rb"stream: [A-Za-z0-9_.() -]{1,200} FOUND", result):
                # Resource-limit heuristics are not proof of malicious content.
                if result.startswith(b"stream: Heuristics.Limits.Exceeded"):
                    return ScanResult(ScanOutcome.INCONCLUSIVE, "SCANNER_RESOURCE_LIMIT", engine_version=engine, definition_version=definitions)
                return ScanResult(ScanOutcome.PROHIBITED, "PROHIBITED_CONTENT", engine_version=engine, definition_version=definitions,definition_time=definition_time)
            if result.endswith(b" ERROR"):
                return ScanResult(ScanOutcome.TECHNICAL_ERROR,"SCANNER_ENGINE_FAILURE",engine_version=engine,definition_version=definitions,definition_time=definition_time)
            return ScanResult(ScanOutcome.TECHNICAL_ERROR,"SCANNER_PROTOCOL_ERROR",engine_version=engine,definition_version=definitions)
        except (TimeoutError, socket.timeout):
            return ScanResult(ScanOutcome.TECHNICAL_ERROR, "SCANNER_TIMEOUT")
        except OSError:
            return ScanResult(ScanOutcome.TECHNICAL_ERROR, "SCANNER_UNAVAILABLE")
        except (ValueError, UnicodeError):
            return ScanResult(ScanOutcome.TECHNICAL_ERROR, "SCANNER_PROTOCOL_ERROR")
