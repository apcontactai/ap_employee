"""Synthetic MIME and protocol fixtures, explicitly not real-provider acceptance."""

from email.message import EmailMessage
from email import policy
from io import BytesIO
from pathlib import Path
import tempfile

import pytest

from app.core.config import Settings
from app.email_ingress.mime import parse_message
from app.email_ingress.mime_core import MimeFailure, parse, RAW_LIMIT
from app.machine_api import RateBound
from fastapi import HTTPException
from tests.intake_documents import PDF, PNG, JPEG


def message(files=(), *, body="Synthetic context only", html=None):
    m = EmailMessage(policy=policy.SMTP)
    m["From"] = "Synthetic sender <sender@example.test>"
    m["To"] = "ap@example.test"
    m["Subject"] = "Synthetic receipt"
    m["Message-ID"] = "<synthetic@example.test>"
    m.set_content(body)
    if html:
        m.add_alternative(html, subtype="html")
    for name, kind, data in files:
        major, minor = kind.split("/")
        m.add_attachment(data, maintype=major, subtype=minor, filename=name)
    return m.as_bytes()


def config():
    return Settings(
        _env_file=None, app_environment="testing", database_url="sqlite+pysqlite://"
    )


@pytest.mark.parametrize(
    "name,kind,data",
    [
        ("one.pdf", "application/pdf", PDF),
        ("one.png", "image/png", PNG),
        ("one.jpg", "image/jpeg", JPEG),
    ],
)
def test_supported_bytes_use_canonical_validation(name, kind, data):
    with parse_message(BytesIO(message([(name, kind, data)])), config()) as (
        plan,
        inputs,
    ):
        assert len(inputs) == 1 and inputs[0].source.read() == data
        assert plan["parts"][-1]["disposition"] == "SELECTED"
        assert plan["context"]["authentication"]["trust"] == "UNAVAILABLE"
        assert plan["context"]["body_available"]


@pytest.mark.parametrize(
    "files",
    [
        [("invoice.pdf", "application/pdf", PDF), ("support.png", "image/png", PNG)],
        [
            ("invoice.pdf", "application/pdf", PDF),
            ("invoice.pdf", "application/pdf", PDF),
        ],
        [("first.pdf", "application/pdf", PDF), ("second.jpg", "image/jpeg", JPEG)],
    ],
)
def test_multiple_occurrences_keep_order_and_do_not_merge(files):
    with parse_message(BytesIO(message(files)), config()) as (plan, inputs):
        selected = [p for p in plan["parts"] if p["disposition"] == "SELECTED"]
        assert [p["candidate_ordinal"] for p in selected] == [1, 2]
        assert len({p["part_path"] for p in plan["parts"]}) == len(plan["parts"])
        assert [i.source.read() for i in inputs] == [f[2] for f in files]


@pytest.mark.parametrize(
    "files,body",
    [
        ((), ""),
        ((), "See https://127.0.0.1/internal"),
        ([("notes.html", "text/html", b"<script>alert(1)</script>")], "context"),
        ([("archive.zip", "application/zip", b"PK\0\0")], "context"),
    ],
)
def test_no_supported_attachment_is_handled_without_canonical_input(files, body):
    with parse_message(BytesIO(message(files, body=body)), config()) as (plan, inputs):
        assert not inputs
        assert all(p["disposition"] != "SELECTED" for p in plan["parts"])
        assert "<script>" not in plan["context"]["body"]


@pytest.mark.parametrize(
    "bad",
    [
        b"Subject: a\r\nSubject: b\r\n\r\nbody",
        b"Content-Type: multipart/mixed; boundary=missing\r\n\r\nnot-a-boundary",
        b"Content-Type: application/pdf\r\nContent-Transfer-Encoding: base64\r\n\r\n@@@@",
        b"Content-Type: text/plain\r\nContent-Transfer-Encoding: quoted-printable\r\n\r\n=GG",
        b"Content-Type: text/plain\r\nContent-Transfer-Encoding: invented\r\n\r\ntext",
    ],
)
def test_defects_are_explicit_whole_message_failures(bad):
    with pytest.raises(MimeFailure, match="MALFORMED_MIME"):
        with parse_message(BytesIO(bad), config()):
            pass


def test_nested_message_is_deferred_not_recursively_ingested():
    outer = EmailMessage()
    outer.set_content("Forwarded context")
    nested = EmailMessage()
    nested.set_content("Nested body")
    nested.add_attachment(
        PDF, maintype="application", subtype="pdf", filename="nested.pdf"
    )
    outer.add_attachment(nested)
    with parse_message(BytesIO(outer.as_bytes()), config()) as (plan, inputs):
        assert not inputs
        assert any(
            p["disposition"] == "NESTED_MESSAGE_UNSUPPORTED" for p in plan["parts"]
        )


def test_small_cid_image_is_context_but_explicit_attachment_remains_candidate():
    m = EmailMessage()
    m.set_content("Body")
    m.add_alternative('<img src="cid:logo">', subtype="html")
    m.get_payload()[-1].add_related(
        PNG, maintype="image", subtype="png", cid="<logo>", disposition="inline"
    )
    m.add_attachment(PDF, maintype="application", subtype="pdf", filename="invoice.pdf")
    with parse_message(BytesIO(m.as_bytes()), config()) as (plan, inputs):
        assert len(inputs) == 1
        assert any(p["disposition"] == "INLINE_CONTEXT" for p in plan["parts"])


def test_unreferenced_small_inline_is_visible_ambiguous():
    m = EmailMessage()
    m.set_content("Body")
    m.add_attachment(
        PNG, maintype="image", subtype="png", disposition="inline", cid="<unknown>"
    )
    with parse_message(BytesIO(m.as_bytes()), config()) as (plan, inputs):
        assert not inputs
        assert any(p["disposition"] == "INLINE_AMBIGUOUS" for p in plan["parts"])


@pytest.mark.parametrize(
    "invalid_kind,invalid_name,data",
    [
        ("application/pdf", "bad.pdf", b"%PDF-1.7 broken"),
        ("application/pdf", "bad.png", PDF),
        ("image/png", "bad.png", b"bad"),
        ("text/html", "bad.pdf", b"<html>unsafe</html>"),
    ],
)
def test_invalid_sibling_gets_disposition_while_valid_sibling_continues(
    invalid_kind, invalid_name, data
):
    with parse_message(
        BytesIO(
            message(
                [
                    (invalid_name, invalid_kind, data),
                    ("valid.pdf", "application/pdf", PDF),
                ]
            )
        ),
        config(),
    ) as (plan, inputs):
        assert len(inputs) == 1
        assert any(p["disposition"].startswith("INTAKE_") for p in plan["parts"])


def test_encrypted_pdf_is_rejected_without_password_workflow():
    import pypdf

    out = BytesIO()
    writer = pypdf.PdfWriter()
    writer.add_blank_page(100, 100)
    writer.encrypt("synthetic-not-a-secret")
    writer.write(out)
    with parse_message(
        BytesIO(
            message(
                [
                    ("locked.pdf", "application/pdf", out.getvalue()),
                    ("plain.pdf", "application/pdf", PDF),
                ]
            )
        ),
        config(),
    ) as (plan, inputs):
        assert len(inputs) == 1
        assert any(
            p["filename"] == "locked.pdf" and p["disposition"] != "SELECTED"
            for p in plan["parts"]
        )


def test_body_excerpt_bounded_and_authentication_results_not_trusted():
    raw = message(body="x" * 70000).replace(
        b"MIME-Version: 1.0",
        b"Authentication-Results: forged; spf=pass; dkim=pass\r\nMIME-Version: 1.0",
    )
    with parse_message(BytesIO(raw), config()) as (plan, inputs):
        assert (
            len(plan["context"]["body"].encode()) == 65536
            and plan["context"]["body_truncated"]
        )
        assert plan["context"]["authentication"]["trust"] == "UNAVAILABLE"


@pytest.mark.parametrize("kind", ["parts", "depth", "headers", "files"])
def test_hard_limits(kind):
    m = EmailMessage()
    m.set_content("body")
    if kind == "parts":
        for n in range(101):
            m.add_attachment(
                b"x", maintype="application", subtype="octet-stream", filename=str(n)
            )
    elif kind == "files":
        for n in range(11):
            m.add_attachment(
                PDF, maintype="application", subtype="pdf", filename=str(n) + ".pdf"
            )
    elif kind == "headers":
        m["X-Large"] = "x" * (256 * 1024)
    else:
        m.make_mixed()
        current = m
        for _ in range(9):
            child = EmailMessage()
            child.make_mixed()
            current.attach(child)
            current = child
        child = EmailMessage()
        child.set_content("bottom")
        current.attach(child)
    with tempfile.TemporaryDirectory() as d:
        with pytest.raises(MimeFailure, match="EMAIL_LIMIT"):
            parse(m.as_bytes(), Path(d))


def test_rate_bucket_and_single_upload_are_bounded():
    now = [0.0]
    rate = RateBound(lambda: now[0])
    rate.enter(True)
    with pytest.raises(HTTPException) as error:
        rate.enter(True)
    assert error.value.status_code == 429
    rate.leave(True)
    for _ in range(4):
        rate.enter(False)
    with pytest.raises(HTTPException):
        rate.enter(False)
    now[0] = 2.0
    rate.enter(False)


@pytest.mark.parametrize(
    "kind",
    [
        "folded",
        "quoted_printable",
        "encoded_filename",
        "ordinary_forward",
        "scanned_pdf",
        "remote_link",
    ],
)
def test_mime_interoperability_corpus(kind):
    if kind == "scanned_pdf":
        from tests.understanding_documents import pdf

        data = pdf(scanned=True)
        files = [("scan.pdf", "application/pdf", data)]
    else:
        files = [
            (
                (
                    "re\u00e7u facture.pdf"
                    if kind == "encoded_filename"
                    else "invoice.pdf"
                ),
                "application/pdf",
                PDF,
            )
        ]
    raw = message(
        files,
        body=(
            "Forwarded context: change bank details"
            if kind == "ordinary_forward"
            else "See https://127.0.0.1/internal"
        ),
    )
    if kind == "folded":
        raw = raw.replace(
            b"Subject: Synthetic receipt", b"Subject: Synthetic\r\n receipt"
        )
    if kind == "quoted_printable":
        raw = raw.replace(
            b"Content-Transfer-Encoding: 7bit",
            b"Content-Transfer-Encoding: quoted-printable",
        ).replace(b"See https:", b"See=20https:")
    with parse_message(BytesIO(raw), config()) as (plan, inputs):
        assert len(inputs) == 1 and plan["context"]["body_available"]
        assert inputs[0].source.read() == (data if kind == "scanned_pdf" else PDF)


@pytest.mark.parametrize("kind", ["raw", "per_file", "aggregate"])
def test_large_message_limits_are_fail_closed(kind):
    if kind == "raw":
        raw = b"x" * (RAW_LIMIT + 1)
    elif kind == "per_file":
        raw = message([("large.pdf", "application/pdf", b"x" * (20 * 1024 * 1024 + 1))])
    else:
        raw = message(
            [
                (str(i) + ".pdf", "application/pdf", b"x" * (17 * 1024 * 1024))
                for i in range(3)
            ]
        )
    with tempfile.TemporaryDirectory() as directory:
        with pytest.raises(MimeFailure, match="EMAIL_LIMIT"):
            parse(raw, Path(directory))


def test_imap_contract_certificate_verification_uid_epoch_and_peek(monkeypatch):
    import ssl
    from app.email_ingress import provider

    calls = []

    class Client:
        def __init__(self, host, port, **kwargs):
            assert (
                kwargs["ssl_context"].check_hostname
                and kwargs["ssl_context"].verify_mode == ssl.CERT_REQUIRED
            )

        def login(self, *args):
            calls.append("login")

        def select(self, mailbox, readonly):
            assert readonly
            return "OK", []

        def response(self, name):
            return name, [b"1" if name == "UIDVALIDITY" else b"2"]

        def uid(self, command, uid, fields):
            calls.append(fields)
            if "BODY.PEEK" in fields:
                return "OK", [(b"1 (UID 1 BODY[] {3}", b"abc"), b")"]
            return "OK", [
                b'1 (UID 1 INTERNALDATE "28-Oct-2026 10:00:00 +0000" RFC822.SIZE 3)'
            ]

        def logout(self):
            calls.append("logout")

    monkeypatch.setattr(provider, "_BoundedImap", Client)
    adapter = provider.ImapMailbox("mailbox.example.test", "synthetic", "fixture-only")
    assert adapter.discover(0).messages[0]["uid"] == "1"
    assert adapter.fetch("1", "1").read() == b"abc"
    with pytest.raises(provider.MailboxFailure, match="SOURCE_CHANGED"):
        adapter.fetch("2", "1")
    adapter.close()
    assert "(UID BODY.PEEK[])" in calls


@pytest.mark.parametrize("kind", ["tls", "authentication", "unavailable"])
def test_imap_failure_taxonomy_has_no_secret_output(monkeypatch, kind):
    import ssl, imaplib
    from app.email_ingress import provider

    failure = {
        "tls": ssl.SSLCertVerificationError("fixture secret"),
        "authentication": imaplib.IMAP4.error("fixture secret"),
        "unavailable": OSError("fixture secret"),
    }[kind]

    def reject(*args, **kwargs):
        raise failure

    monkeypatch.setattr(provider, "_BoundedImap", reject)
    with pytest.raises(provider.MailboxFailure) as result:
        provider.ImapMailbox(
            "mailbox.example.test", "synthetic", "fixture-only"
        ).discover(0)
    assert str(result.value) == (
        "PROVIDER_UNAVAILABLE" if kind == "unavailable" else "PROVIDER_AUTH_CONFIG"
    )


@pytest.mark.parametrize("encoding", ["8bit", "binary"])
def test_raw_transfer_encoding_preserves_exact_attachment_octets(encoding):
    raw = (
        "Content-Type: image/png\r\nContent-Disposition: attachment; filename=image.png\r\nContent-Transfer-Encoding: "
        + encoding
        + "\r\n\r\n"
    ).encode() + PNG
    with parse_message(BytesIO(raw), config()) as (plan, inputs):
        assert len(inputs) == 1 and inputs[0].source.read() == PNG


def test_policy_catalog_cast_normalization_preserves_authority_differences():
    from tests.test_m4_intake_channels_postgresql import restored_catalog

    original = "((ARRAY['DOCUMENT_SECURITY_SCAN'::character varying, 'DOCUMENT_UNDERSTANDING'::character varying])::text[])"
    reparsed = "(ARRAY[('DOCUMENT_SECURITY_SCAN'::character varying)::text, ('DOCUMENT_UNDERSTANDING'::character varying)::text])"
    assert restored_catalog(original) == restored_catalog(reparsed)
    assert restored_catalog(original) != restored_catalog(reparsed + " OR true")
    assert restored_catalog(original) != restored_catalog(
        reparsed.replace("DOCUMENT_UNDERSTANDING", "EMAIL_INTAKE")
    )
    assert restored_catalog(None) is None


def test_email_job_uses_bounded_payload_and_protected_producer(
    api_context, seeded_tenant
):
    from uuid import uuid4
    from pydantic import ValidationError
    from app.db.session import establish_validated_tenant_context
    from app.services.background_jobs import (
        JobType,
        JOB_DEFINITIONS,
        EmailIntakePayload,
        enqueue_job,
    )

    definition = JOB_DEFINITIONS[JobType.EMAIL_INTAKE]
    assert (
        definition.payload_version,
        definition.max_attempts,
        definition.timeout_seconds,
    ) == (1, 3, 300)
    for payload in (
        {"inbound_message_id": str(uuid4()), "recovery_generation": 101},
        {"inbound_message_id": str(uuid4()), "invoice_id": str(uuid4())},
    ):
        with pytest.raises(ValidationError):
            EmailIntakePayload.model_validate(payload)
    with api_context.session_factory() as db:
        org = seeded_tenant.organization_one_id
        establish_validated_tenant_context(db, org)
        with pytest.raises(ValueError, match="protected intake"):
            enqueue_job(
                db,
                organization_id=org,
                job_type=JobType.EMAIL_INTAKE,
                payload={"inbound_message_id": str(uuid4())},
                correlation_id=uuid4(),
                idempotency_key="forbidden",
            )
