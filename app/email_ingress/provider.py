"""Provider-neutral polling contract and read-only, certificate-verified IMAP."""

from dataclasses import dataclass
from io import BytesIO
import imaplib
import re
import ssl
import time
from datetime import datetime, timezone
from typing import Protocol

from app.email_ingress.mime_core import RAW_LIMIT


class MailboxFailure(RuntimeError):
    pass


@dataclass(frozen=True)
class Discovery:
    epoch: str
    messages: tuple[dict, ...]
    scan_end: int


class Mailbox(Protocol):
    def discover(self, cursor: int) -> Discovery: ...
    def fetch(self, epoch: str, uid: str): ...
    def close(self): ...


class _BoundedImap(imaplib.IMAP4_SSL):
    def read(self, size):
        if size > RAW_LIMIT:
            raise MailboxFailure("EMAIL_LIMIT")
        return super().read(size)

    def readline(self):
        line = self.file.readline(256 * 1024 + 1)
        if len(line) > 256 * 1024:
            raise MailboxFailure("EMAIL_LIMIT")
        return line


class ImapMailbox:
    """Never STORE/EXPUNGE/move messages; provider retention is an operator prerequisite."""

    def __init__(self, host, username, password, *, port=993, mailbox="INBOX"):
        if (
            not host
            or not username
            or not password
            or any(c in mailbox for c in "\r\n\x00")
        ):
            raise MailboxFailure("PROVIDER_AUTH_CONFIG")
        self.host, self.port, self.username, self.password, self.mailbox = (
            host,
            port,
            username,
            password,
            mailbox,
        )
        self.client = None

    def _connect(self):
        try:
            if self.client is None:
                self.client = _BoundedImap(
                    self.host,
                    self.port,
                    ssl_context=ssl.create_default_context(),
                    timeout=20,
                )
                self.client.login(self.username, self.password)
            status, _ = self.client.select(self.mailbox, readonly=True)
            if status != "OK":
                raise MailboxFailure("SOURCE_UNAVAILABLE")
            epoch = self.client.response("UIDVALIDITY")[1][0]
            next_uid = self.client.response("UIDNEXT")[1][0]
            if (
                not epoch
                or not next_uid
                or not epoch.isdigit()
                or not next_uid.isdigit()
            ):
                raise MailboxFailure("PROVIDER_AUTH_CONFIG")
            return epoch.decode("ascii"), int(next_uid)
        except MailboxFailure:
            raise
        except ssl.SSLCertVerificationError:
            self.close()
            raise MailboxFailure("PROVIDER_AUTH_CONFIG") from None
        except imaplib.IMAP4.error:
            self.close()
            raise MailboxFailure("PROVIDER_AUTH_CONFIG") from None
        except (OSError, ValueError, TypeError, IndexError):
            self.close()
            raise MailboxFailure("PROVIDER_UNAVAILABLE") from None

    def discover(self, cursor):
        epoch, next_uid = self._connect()
        end = max(cursor, min(next_uid - 1, cursor + 25))
        if end == cursor:
            return Discovery(epoch, (), end)
        try:
            status, data = self.client.uid(
                "fetch",
                str(cursor + 1) + ":" + str(end),
                "(UID INTERNALDATE RFC822.SIZE)",
            )
            if status != "OK":
                raise MailboxFailure("PROVIDER_UNAVAILABLE")
            messages = []
            for line in data:
                if line is None:
                    continue
                if not isinstance(line, bytes):
                    raise MailboxFailure("PROVIDER_UNAVAILABLE")
                if len(line) > 1024:
                    raise MailboxFailure("EMAIL_LIMIT")
                match = re.search(rb"\bUID ([0-9]+)\b", line)
                if not match:
                    continue
                uid = int(match[1])
                if not cursor < uid <= end:
                    raise MailboxFailure("PROVIDER_UNAVAILABLE")
                stamp = imaplib.Internaldate2tuple(line)
                messages.append(
                    {
                        "uid": str(uid),
                        "received_at": (
                            datetime.fromtimestamp(
                                time.mktime(stamp), timezone.utc
                            ).isoformat()
                            if stamp
                            else None
                        ),
                    }
                )
            if len(messages) > 25:
                raise MailboxFailure("EMAIL_LIMIT")
            return Discovery(epoch, tuple(messages), end)
        except MailboxFailure:
            raise
        except (OSError, imaplib.IMAP4.error):
            self.close()
            raise MailboxFailure("PROVIDER_UNAVAILABLE") from None

    def fetch(self, epoch, uid):
        observed, _ = self._connect()
        if observed != epoch:
            raise MailboxFailure("SOURCE_CHANGED")
        if not re.fullmatch(r"[0-9]{1,10}", uid):
            raise MailboxFailure("SOURCE_UNAVAILABLE")
        try:
            status, data = self.client.uid("fetch", uid, "(UID BODY.PEEK[])")
            literals = [row for row in data if isinstance(row, tuple) and len(row) == 2]
            if status != "OK" or len(literals) != 1:
                raise MailboxFailure("SOURCE_UNAVAILABLE")
            identity = re.search(rb"\bUID ([0-9]+)\b", literals[0][0])
            if not identity or int(identity[1]) != int(uid):
                raise MailboxFailure("SOURCE_CHANGED")
            if len(literals[0][1]) > RAW_LIMIT:
                raise MailboxFailure("EMAIL_LIMIT")
            return BytesIO(literals[0][1])
        except MailboxFailure:
            raise
        except (OSError, imaplib.IMAP4.error):
            self.close()
            raise MailboxFailure("PROVIDER_UNAVAILABLE") from None

    def close(self):
        if self.client is not None:
            try:
                self.client.logout()
            except (OSError, imaplib.IMAP4.error):
                pass
            self.client = None
