"""Pure, bounded MIME selection inside the isolated parser process."""

import base64
from email import policy
from email.parser import BytesParser
from hashlib import sha256
from io import BytesIO
import quopri
import re

RAW_LIMIT = 72 * 1024 * 1024
FILE_LIMIT = 20 * 1024 * 1024
TOTAL_LIMIT = 50 * 1024 * 1024


class MimeFailure(ValueError):
    pass


def bounded_text(value, limit):
    value = str(value or "").replace("\x00", "")
    raw = value.encode("utf-8", "replace")
    return raw[:limit].decode("utf-8", "ignore"), len(raw) > limit


def decode_part(part):
    encoding = str(part.get("Content-Transfer-Encoding", "7bit")).lower().strip()
    if encoding in ("7bit", "8bit", "binary"):
        # decode=False is a display API that can replace surrogateescaped octets.
        # Preserve the exact source bytes for canonical file identity.
        raw = part.get_payload(decode=True)
        if not isinstance(raw, bytes) or (
            encoding == "7bit" and any(b > 127 for b in raw)
        ):
            raise MimeFailure("MALFORMED_MIME")
        return raw
    value = part.get_payload()
    if not isinstance(value, str):
        raise MimeFailure("MALFORMED_MIME")
    try:
        raw = value.encode("ascii")
        if encoding == "base64":
            return base64.b64decode(re.sub(rb"[\r\n\t ]", b"", raw), validate=True)
        if encoding == "quoted-printable":
            if re.search(rb"=(?![0-9A-Fa-f]{2}|\r?\n)", raw):
                raise ValueError
            return quopri.decodestring(raw)
        raise ValueError
    except (ValueError, UnicodeError) as error:
        raise MimeFailure("MALFORMED_MIME") from error


def parse(raw, root):
    if len(raw) > RAW_LIMIT:
        raise MimeFailure("EMAIL_LIMIT")
    try:
        message = BytesParser(
            policy=policy.default.clone(raise_on_defect=True)
        ).parsebytes(raw)
        parts, headers, nodes = [], 0, 0
        singleton = {
            "subject",
            "from",
            "sender",
            "reply-to",
            "date",
            "message-id",
            "content-type",
            "content-transfer-encoding",
            "content-disposition",
            "mime-version",
        }

        def inspect(part, depth):
            nonlocal headers, nodes
            nodes += 1
            if depth > 8 or nodes > 100:
                raise MimeFailure("EMAIL_LIMIT")
            seen = set()
            for key, value in part.raw_items():
                headers += (
                    len(key.encode())
                    + len(value.encode("utf-8", "surrogateescape"))
                    + 4
                )
                lower = key.lower()
                if lower in singleton and lower in seen:
                    raise MimeFailure("MALFORMED_MIME")
                seen.add(lower)
            if headers > 256 * 1024:
                raise MimeFailure("EMAIL_LIMIT")
            if part.defects or any(
                getattr(value, "defects", ()) for _, value in part.items()
            ):
                raise MimeFailure("MALFORMED_MIME")
            if part.is_multipart():
                for child in part.get_payload():
                    inspect(child, depth + 1)

        inspect(message, 1)
        leaves = []

        def walk(part, path):
            if part.get_content_type() == "message/rfc822":
                leaves.append((part, path, None))
            elif part.is_multipart():
                for index, child in enumerate(part.get_payload(), 1):
                    walk(child, path + "." + str(index))
            else:
                leaves.append((part, path, decode_part(part)))

        walk(message, "1")
        html = b"".join(
            data
            for p, _, data in leaves
            if data and p.get_content_type() == "text/html"
        )
        referenced = {x.lower() for x in re.findall(rb"cid:([^\s'\"<>\)]+)", html)}
        context = {
            "subject": bounded_text(message.get("Subject"), 1000)[0],
            "body": "",
            "body_available": False,
            "body_truncated": False,
            "headers_truncated": False,
            "source_sha256": sha256(raw).hexdigest(),
        }
        for key in (
            "From",
            "Sender",
            "Reply-To",
            "To",
            "Cc",
            "Message-ID",
            "In-Reply-To",
            "References",
        ):
            value, truncated = bounded_text(
                ", ".join(str(v) for v in message.get_all(key, [])),
                2048 if key in ("To", "Cc", "References") else 1000,
            )
            context[key.lower().replace("-", "_")] = value
            context["headers_truncated"] |= truncated
        selected, total = 0, 0
        for part, path, data in leaves:
            kind = part.get_content_type()
            disposition = part.get_content_disposition()
            name = bounded_text(part.get_filename(), 255)[0] or (
                "document."
                + {
                    "application/pdf": "pdf",
                    "image/png": "png",
                    "image/jpeg": "jpg",
                }.get(kind, "bin")
            )
            cid = bounded_text(part.get("Content-ID"), 255)[0].strip("<>")
            row = {
                "part_path": path,
                "filename": name,
                "claimed_content_type": kind[:100],
                "content_disposition": (disposition or "")[:40],
                "content_id": cid or None,
                "provider_part_id": None,
                "size_bytes": len(data) if data is not None else 0,
                "candidate_ordinal": None,
            }
            if data is None:
                row["disposition"] = "NESTED_MESSAGE_UNSUPPORTED"
                row["size_bytes"] = len(part.as_bytes(policy=policy.SMTP))
            elif (
                kind in ("text/plain", "text/html")
                and not part.get_filename()
                and disposition != "attachment"
            ):
                row["disposition"] = "BODY_CONTEXT"
                if kind == "text/plain":
                    charset = part.get_content_charset() or "utf-8"
                    try:
                        text = data.decode(charset, "replace")
                    except LookupError:
                        raise MimeFailure("MALFORMED_MIME") from None
                    body, truncated = bounded_text(context["body"] + text, 65536)
                    context.update(
                        body=body,
                        body_available=True,
                        body_truncated=context["body_truncated"] or truncated,
                    )
            elif kind in (
                "application/pdf",
                "image/png",
                "image/jpeg",
            ) or name.lower().endswith((".pdf", ".png", ".jpg", ".jpeg")):
                pick = True
                if kind.startswith("image/") and disposition != "attachment":
                    from PIL import Image

                    try:
                        with Image.open(BytesIO(data)) as image:
                            small = max(image.size) <= 256 and len(data) <= 32768
                    except Exception:
                        small = False
                    if small:
                        pick = False
                        row["disposition"] = (
                            "INLINE_CONTEXT"
                            if cid.encode("utf-8").lower() in referenced
                            else "INLINE_AMBIGUOUS"
                        )
                if pick:
                    selected += 1
                    total += len(data)
                    if selected > 10 or len(data) > FILE_LIMIT or total > TOTAL_LIMIT:
                        raise MimeFailure("EMAIL_LIMIT")
                    row.update(disposition="SELECTED", candidate_ordinal=selected)
                    (root / ("candidate_" + str(selected))).write_bytes(data)
            else:
                row["disposition"] = "UNSUPPORTED_TYPE"
            parts.append(row)
        return {"context": context, "parts": parts}
    except MimeFailure:
        raise
    except MemoryError:
        raise MimeFailure("EMAIL_LIMIT") from None
    except Exception as error:
        raise MimeFailure("MALFORMED_MIME") from error
