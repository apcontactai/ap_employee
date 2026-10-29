"""Real isolated PostgreSQL human trust boundary; all URLs verified before DDL."""
import copy
import json
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from uuid import UUID, uuid4

from alembic import command
import pytest
from sqlalchemy import create_engine, select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session
from sqlalchemy import event

from app.db.session import establish_validated_tenant_context
from app.domain.document_review import DocumentPromotion, DocumentReviewRevision
from app.domain.models import Invoice, InvoiceLineVersion, InvoiceVersion, Vendor
from app.schemas.document_review import InitializeReview, PromoteReview, ReopenReview, ReviewSnapshot, SaveReview, fingerprint
from app.services import document_review as review
from tests.test_m4_understanding_postgresql import pg as understanding_pg, work as understanding_work, release, claim, finish, snapshot as machine_snapshot

HEAD = "0031_trusted_review_promotion"
PREVIOUS = "0030_document_understanding"
TABLES = ("document_reviews", "document_review_revisions", "document_promotions")


@pytest.fixture(scope="module")
def pg():
    original = understanding_pg.__wrapped__()
    pg = next(original)
    try:
        command.upgrade(pg.config, HEAD)
        with pg.migration.begin() as c:
            # Reproduce established human API baseline, never worker elevation.
            c.execute(text("GRANT SELECT,INSERT ON invoices,vendors TO ap_employee_user"))
            c.execute(text("GRANT UPDATE ON invoices TO ap_employee_user"))
            c.execute(text("GRANT SELECT ON legal_entities,membership_legal_entity_scopes TO ap_employee_user"))
        yield pg
    finally:
        command.downgrade(pg.config, PREVIOUS)
        with pytest.raises(StopIteration):
            next(original)


@pytest.fixture
def work(pg, tmp_path):
    original = understanding_work.__wrapped__(pg, tmp_path)
    w = next(original)
    try:
        for tenant in (w.a, w.b):
            with pg.migration.begin() as c:
                c.execute(text("SELECT set_config('app.current_organization_id',:org,true)"), {"org": str(tenant.organization_id)})
                c.execute(text("INSERT INTO role_permissions(role_id,permission_id) SELECT a.role_id,p.id FROM membership_role_assignments a JOIN organization_memberships m ON m.id=a.membership_id CROSS JOIN permissions p WHERE m.user_id=:usr AND m.organization_id=:org AND p.code IN ('invoice.read','invoice.correct','invoice.create','invoice.review','vendor.read') ON CONFLICT DO NOTHING"), {"usr": tenant.user_id, "org": tenant.organization_id})
                vendor_id = uuid4()
                c.execute(text("INSERT INTO vendors(id,organization_id,name) VALUES (:id,:org,:name)"),
                          {"id": vendor_id, "org": tenant.organization_id, "name": "Synthetic review supplier " + str(vendor_id)})
                if tenant is w.a:
                    w.vendor_id = vendor_id
                else:
                    w.other_vendor_id = vendor_id
        yield w
    finally:
        with pg.migration.begin() as c:
            # Fixture-only cleanup of this module's synthetic rows. All seven
            # URLs were verified before setup; no runtime behavior uses owner
            # authority or disables integrity checks. FK cycles require a
            # single disposable-test cleanup operation after assertions finish.
            c.execute(text("TRUNCATE document_promotions,document_review_revisions,document_reviews,invoice_line_versions,invoice_versions,document_links,invoices,vendors CASCADE"))
            if getattr(w, "cleanup_entities", None):
                c.execute(text("DELETE FROM membership_legal_entity_scopes WHERE legal_entity_id=ANY(:ids)"), {"ids": w.cleanup_entities})
                c.execute(text("DELETE FROM legal_entities WHERE id=ANY(:ids)"), {"ids": w.cleanup_entities})
        with pytest.raises(StopIteration):
            next(original)


@pytest.fixture
def source(pg, work):
    result = release(pg, work)
    c = claim(pg)
    finish(pg, c)
    return UUID(result["attachments"][0]["document_id"]), c.run_id


def initialize(pg, work, source):
    doc, attempt = source
    with Session(pg.runtime) as db:
        return review.initialize_review(db, tenant=work.a, document_id=doc,
            payload=InitializeReview(source_attempt_id=attempt), key="initialize")


def assertion(value, state=None):
    return dict(value=value, state=state or ("RESOLVED" if value is not None else "MISSING"),
        basis="HUMAN_ASSERTION", source_field_id=None, evidence_ids=[], citation=None)


def ready_snapshot(result, work):
    s = copy.deepcopy(result["revision"]["snapshot"])
    s.update(source_complete=True, vendor_id=str(work.vendor_id))
    for name, value in {"vendor_name": "Synthetic Supplier", "invoice_number": "SYNTHETIC-1", "invoice_date": "2026-10-25", "currency": "INR", "total": "200.00"}.items():
        if s["headers"][name]["state"] != "RESOLVED":
            s["headers"][name] = assertion(value)
    for line in s["lines"]:
        line["disposition"] = "INCLUDED"
        if line["fields"]["description"]["state"] != "RESOLVED":
            line["fields"]["description"] = assertion("Office paper")
        for name in ("quantity", "unit_price", "tax_rate", "tax", "total", "discount", "taxable_value"):
            if line["fields"][name]["state"] not in ("RESOLVED", "MISSING"):
                line["fields"][name] = assertion(None)
    return s


def save(pg, work, source, opened, snapshot=None, key="save"):
    with Session(pg.runtime) as db:
        return review.save_review(db, tenant=work.a, document_id=source[0],
            payload=SaveReview(source_attempt_id=source[1], snapshot=ReviewSnapshot.model_validate(snapshot or ready_snapshot(opened, work))),
            expected=opened["row_version"], key=key)


def promote(pg, work, source, saved, key="promote", reason="Reviewed printed invoice facts", expected_invoice=None):
    with Session(pg.runtime) as db:
        return review.promote_review(db, tenant=work.a, document_id=source[0],
            payload=PromoteReview(review_revision_id=UUID(saved["revision"]["id"]),
                expected_invoice_row_version=expected_invoice, reason=reason), expected=saved["row_version"], key=key)


def counts(pg, tenant):
    with Session(pg.runtime) as db:
        establish_validated_tenant_context(db, tenant.organization_id)
        return {table: db.scalar(text("SELECT count(*) FROM public." + table + " WHERE organization_id=:org"), {"org": tenant.organization_id})
                for table in (*TABLES, "invoices", "invoice_versions", "invoice_line_versions", "document_links")}


def test_empty_migration_lifecycle(pg):
    command.downgrade(pg.config, PREVIOUS)
    command.upgrade(pg.config, HEAD)


def test_trusted_happy_path_preserves_machine_and_creates_once(pg, work, source):
    before = machine_snapshot(pg, work.a)
    opened = initialize(pg, work, source)
    assert counts(pg, work.a)["invoices"] == 0
    saved = save(pg, work, source, opened)
    assert saved["readiness"]["ready"], saved["readiness"]
    receipt = promote(pg, work, source, saved)
    assert promote(pg, work, source, saved) == receipt
    state = counts(pg, work.a)
    assert state["invoices"] == state["invoice_versions"] == state["document_links"] == state["document_promotions"] == 1
    assert state["invoice_line_versions"] == len(saved["revision"]["snapshot"]["lines"])
    after = machine_snapshot(pg, work.a)
    for table in ("document_understanding_attempts", "extraction_fields", "evidence_anchors"):
        assert after[table] == before[table]
    with Session(pg.runtime) as db:
        establish_validated_tenant_context(db, work.a.organization_id)
        invoice = db.get(Invoice, UUID(receipt["invoice_id"]))
        version = db.get(InvoiceVersion, UUID(receipt["invoice_version_id"]))
        assert invoice.current_version_id == version.id and version.version_number == 1
        assert version.creation_transaction_id is not None


def test_real_local_provider_candidates_promote_without_fact_replacement(pg, work):
    from io import BytesIO
    from app.understanding.local import LocalProvider, LocalSettings
    from tests.understanding_documents import pdf

    content = pdf()
    result = release(pg, work, content=content)
    claimed = claim(pg)
    observed = LocalProvider(LocalSettings()).understand(BytesIO(content), content_type="application/pdf")
    assert observed.classification == "INVOICE" and observed.outcome == "CANDIDATES"
    finish(pg, claimed, observed)
    source = UUID(result["attachments"][0]["document_id"]), claimed.run_id
    before = machine_snapshot(pg, work.a)
    opened = initialize(pg, work, source)
    s = copy.deepcopy(opened["revision"]["snapshot"])
    s.update(source_complete=True, vendor_id=str(work.vendor_id))
    for line in s["lines"]:
        line["disposition"] = "INCLUDED"
    saved = save(pg, work, source, opened, s)
    assert saved["readiness"]["ready"], saved["readiness"]
    assert all(s["headers"][name]["basis"] == "MACHINE_CANDIDATE"
               for name in ("vendor_name", "invoice_number", "invoice_date", "currency", "total"))
    receipt = promote(pg, work, source, saved)
    with Session(pg.runtime) as db:
        establish_validated_tenant_context(db, work.a.organization_id)
        version = db.get(InvoiceVersion, UUID(receipt["invoice_version_id"]))
        line = db.scalar(select(InvoiceLineVersion).where(InvoiceLineVersion.invoice_version_id == version.id))
        assert version.invoice_number == "INV-123" and version.total == 200
        assert line.description == "Office paper" and line.quantity == 2 and line.unit_price == 100 and line.line_total == 200
    after = machine_snapshot(pg, work.a)
    assert before["extraction_fields"] == after["extraction_fields"]
    assert before["evidence_anchors"] == after["evidence_anchors"]


def test_snapshot_hash_and_save_retry_are_canonical(pg, work, source):
    opened = initialize(pg, work, source)
    s = ready_snapshot(opened, work)
    saved = save(pg, work, source, opened, s)
    assert saved["revision"]["snapshot_sha256"] == fingerprint(s)
    assert save(pg, work, source, opened, s)["revision"]["id"] == saved["revision"]["id"]
    s["headers"]["total"] = assertion("201.00")
    with pytest.raises(review.ReviewError, match="IDEMPOTENCY_CONFLICT"):
        save(pg, work, source, opened, s)


def test_human_assertion_does_not_create_machine_evidence(pg, work, source):
    opened = initialize(pg, work, source)
    before = machine_snapshot(pg, work.a)
    s = ready_snapshot(opened, work)
    s["headers"]["total"] = assertion("18540.00")
    saved = save(pg, work, source, opened, s)
    receipt = promote(pg, work, source, saved)
    with Session(pg.runtime) as db:
        establish_validated_tenant_context(db, work.a.organization_id)
        assert str(db.get(InvoiceVersion, UUID(receipt["invoice_version_id"])).total) == "18540.00"
    after = machine_snapshot(pg, work.a)
    assert before["extraction_fields"] == after["extraction_fields"]
    assert before["evidence_anchors"] == after["evidence_anchors"]


@pytest.mark.parametrize("missing", ["vendor_name", "invoice_number", "invoice_date", "currency", "total"])
def test_required_unresolved_blocks(pg, work, source, missing):
    opened = initialize(pg, work, source)
    s = ready_snapshot(opened, work)
    s["headers"][missing] = assertion(None)
    saved = save(pg, work, source, opened, s)
    assert not saved["readiness"]["ready"]
    with pytest.raises(review.ReviewError, match="NOT_READY"):
        promote(pg, work, source, saved)
    assert counts(pg, work.a)["invoices"] == 0


def test_no_silent_machine_line_loss(pg, work, source):
    opened = initialize(pg, work, source)
    s = ready_snapshot(opened, work)
    assert s["lines"]
    s["lines"] = []
    with pytest.raises(review.ReviewError, match="LINE_OMITTED"):
        save(pg, work, source, opened, s)
    assert counts(pg, work.a)["document_review_revisions"] == 1


@pytest.mark.parametrize("classification", ["SUPPORTING_DOCUMENT", "OTHER", "UNKNOWN"])
def test_non_invoice_review_never_creates_invoice(pg, work, source, classification):
    opened = initialize(pg, work, source)
    s = ready_snapshot(opened, work)
    s["classification"] = classification
    saved = save(pg, work, source, opened, s)
    with pytest.raises(review.ReviewError, match="NOT_READY"):
        promote(pg, work, source, saved)
    assert counts(pg, work.a)["invoices"] == 0


@pytest.mark.parametrize("adjustment", [None, "discount", "freight", "other_charges", "rounding",
    "taxable_value", "cgst", "sgst", "igst", "cess"])
def test_arithmetic_applies_only_to_supported_composition(pg, work, source, adjustment):
    opened = initialize(pg, work, source)
    s = ready_snapshot(opened, work)
    s["headers"].update(subtotal=assertion("100.00"), tax=assertion("18.00"), total=assertion("200.00"))
    if adjustment:
        s["headers"][adjustment] = assertion("1.00")
    saved = save(pg, work, source, opened, s)
    if adjustment:
        assert saved["readiness"]["ready"]
        assert saved["readiness"]["amount_consistency"] == "NOT_DETERMINISTICALLY_VERIFIED"
        promote(pg, work, source, saved)
    else:
        assert "AMOUNT_COMPONENTS_MISMATCH" in saved["readiness"]["blockers"]


def test_stale_review_and_promotion(pg, work, source):
    opened = initialize(pg, work, source)
    saved = save(pg, work, source, opened)
    with pytest.raises(review.ReviewError) as stale:
        save(pg, work, source, opened, key="other-save")
    assert stale.value.status == 412
    promote(pg, work, source, saved)
    with pytest.raises(review.ReviewError) as stale:
        promote(pg, work, source, saved, key="other-promote")
    assert stale.value.status == 412 and counts(pg, work.a)["invoice_versions"] == 1


def test_late_line_insert_and_transaction_spoof_rejected(pg, work, source):
    saved = save(pg, work, source, initialize(pg, work, source))
    receipt = promote(pg, work, source, saved)
    for sql in (
        "INSERT INTO invoice_line_versions(id,organization_id,invoice_version_id,line_position) VALUES (:id,:org,:version,100)",
        "UPDATE invoice_line_versions SET description='forged' WHERE invoice_version_id=:version",
        "DELETE FROM invoice_line_versions WHERE invoice_version_id=:version",
        "UPDATE invoice_versions SET total=1 WHERE id=:version",
        "INSERT INTO invoice_versions(id,organization_id,invoice_id,version_number,origin,vendor_id,created_by_actor_type,created_by_user_id,creation_transaction_id) VALUES (:id,:org,:invoice,2,'DIRECT_ENTRY',:vendor,'HUMAN',:usr,pg_current_xact_id())",
    ):
        with Session(pg.runtime) as db:
            establish_validated_tenant_context(db, work.a.organization_id)
            with pytest.raises(DBAPIError):
                db.execute(text(sql), {"id": uuid4(), "org": work.a.organization_id, "version": UUID(receipt["invoice_version_id"]),
                    "invoice": UUID(receipt["invoice_id"]), "vendor": work.vendor_id, "usr": work.a.user_id})


def _raw_pending_promotion(db, work, source, saved, *, malformed=None):
    """Assemble the consequence with raw runtime SQL, without service validation."""
    from app.domain.review_facts import HEADER_COLUMNS, LINE_COLUMNS
    establish_validated_tenant_context(db, work.a.organization_id)
    assert db.scalar(text("SELECT current_user")) == "ap_employee_user"
    s = saved["revision"]["snapshot"]
    ids = dict(org=work.a.organization_id, usr=work.a.user_id, doc=source[0],
        invoice=uuid4(), version=uuid4(), receipt=uuid4(), audit=uuid4(),
        revision=UUID(saved["revision"]["id"]), head=UUID(saved["review_id"]),
        vendor=UUID(s["vendor_id"]), expected=saved["row_version"])
    db.execute(text("INSERT INTO invoices(id,organization_id,vendor_id,status) VALUES (:invoice,:org,:vendor,'NEEDS_REVIEW')"), ids)
    columns = ",".join(HEADER_COLUMNS.values())
    values = {name: review._typed(name, s["headers"][name]["value"]) for name in HEADER_COLUMNS}
    db.execute(text("INSERT INTO invoice_versions(id,organization_id,invoice_id,version_number,origin,vendor_id,source_review_revision_id,created_by_actor_type,created_by_user_id,reason," + columns + ") VALUES (:version,:org,:invoice,1,'PROMOTION',:vendor,:revision,'HUMAN',:usr,'Synthetic raw review'," + ",".join(":" + name for name in HEADER_COLUMNS) + ")"), {**ids, **values})
    mapping = []
    included = [line for line in s["lines"] if line["disposition"] == "INCLUDED"]
    for position, line in enumerate(included, 1):
        line_id = uuid4()
        mapping.append(dict(review_line_id=line["id"], line_version_id=str(line_id), position=position))
        if malformed == "missing" and position == len(included):
            continue
        fields = {name: review._typed(name, line["fields"][name]["value"]) for name in LINE_COLUMNS}
        db.execute(text("INSERT INTO invoice_line_versions(id,organization_id,invoice_version_id,line_position," + ",".join(LINE_COLUMNS.values()) + ") VALUES (:line,:org,:version,:position," + ",".join(":" + name for name in LINE_COLUMNS) + ")"), {**ids, **fields, "line": line_id, "position": position})
    if malformed == "extra":
        db.execute(text("INSERT INTO invoice_line_versions(id,organization_id,invoice_version_id,line_position) VALUES (:line,:org,:version,99)"), {**ids, "line": uuid4()})
    if malformed == "wrong_review_identity":
        mapping[0]["review_line_id"] = str(uuid4())
    if malformed == "duplicate_mapping":
        mapping[-1]["line_version_id"] = mapping[0]["line_version_id"]
    db.execute(text("INSERT INTO audit_events(id,organization_id,actor_user_id,event_type,entity_type,entity_id,metadata) VALUES (:audit,:org,:usr,'document.promoted','document_promotion',:receipt,'{}')"), ids)
    db.execute(text("INSERT INTO document_promotions(id,organization_id,document_id,review_id,review_revision_id,actor_user_id,membership_id,idempotency_key,expected_row_version,invoice_id,invoice_version_id,reason,line_mapping,audit_event_id) VALUES (:receipt,:org,:doc,:head,:revision,:usr,(SELECT id FROM organization_memberships WHERE organization_id=:org AND user_id=:usr),'raw-promotion',:expected,:invoice,:version,'Synthetic raw review',CAST(:mapping AS jsonb),:audit)"), {**ids, "mapping": json.dumps(mapping)})
    db.execute(text("INSERT INTO document_links(id,organization_id,document_id,invoice_id,created_by_actor_type,created_by_user_id) VALUES (:link,:org,:doc,:invoice,'HUMAN',:usr)"), {**ids, "link": uuid4()})
    db.execute(text("UPDATE invoices SET current_version_id=:version WHERE id=:invoice AND organization_id=:org"), ids)
    db.execute(text("UPDATE document_reviews SET invoice_id=:invoice,row_version=row_version+1 WHERE id=:head AND organization_id=:org"), ids)
    return ids, mapping


@pytest.mark.parametrize("force_immediate", [False, True])
def test_raw_promotion_final_mapped_lines_commit_with_normal_or_immediate_checks(pg, work, source, force_immediate):
    opened = initialize(pg, work, source)
    s = ready_snapshot(opened, work)
    added = copy.deepcopy(s["lines"][0])
    added.update(id=str(uuid4()), origin="HUMAN", source_line_position=None)
    added["fields"] = {name: assertion(value["value"], value["state"]) for name, value in added["fields"].items()}
    s["lines"].append(added)
    saved = save(pg, work, source, opened, s)
    with Session(pg.runtime) as db:
        ids, mapping = _raw_pending_promotion(db, work, source, saved)
        if force_immediate:
            db.execute(text("SET CONSTRAINTS ALL IMMEDIATE"))
        db.commit()
    assert counts(pg, work.a)["invoice_line_versions"] == len(mapping) == 2


@pytest.mark.parametrize("mutation", ["extra", "extra_deferred_again", "duplicate", "update", "delete"])
def test_raw_set_constraints_immediate_cannot_bypass_final_line_set(pg, work, source, mutation):
    saved = save(pg, work, source, initialize(pg, work, source))
    before = counts(pg, work.a)
    with Session(pg.runtime) as db:
        ids, mapping = _raw_pending_promotion(db, work, source, saved)
        db.execute(text("SET CONSTRAINTS ALL IMMEDIATE"))
        if mutation == "extra_deferred_again":
            db.execute(text("SET CONSTRAINTS review_line_complete DEFERRED"))
            db.execute(text("INSERT INTO invoice_line_versions(id,organization_id,invoice_version_id,line_position) VALUES (:line,:org,:version,99)"), {**ids, "line": uuid4()})
            with pytest.raises(DBAPIError, match="PROMOTION_INCOMPLETE_LINES"):
                db.commit()
        else:
            sql = {
                "extra": "INSERT INTO invoice_line_versions(id,organization_id,invoice_version_id,line_position) VALUES (:line,:org,:version,99)",
                "duplicate": "INSERT INTO invoice_line_versions(id,organization_id,invoice_version_id,line_position) VALUES (:line,:org,:version,1)",
                "update": "UPDATE invoice_line_versions SET description='changed after checks' WHERE invoice_version_id=:version",
                "delete": "DELETE FROM invoice_line_versions WHERE invoice_version_id=:version",
            }[mutation]
            with pytest.raises(DBAPIError):
                db.execute(text(sql), {**ids, "line": UUID(mapping[0]["line_version_id"]) if mutation == "duplicate" else uuid4()})
            # The caller may still try to finish the transaction after the
            # immediate failure. PostgreSQL must not retain any consequence.
            try:
                db.commit()
            except DBAPIError:
                db.rollback()
        db.rollback()
    assert counts(pg, work.a) == before


@pytest.mark.parametrize("malformed", ["missing", "extra", "duplicate_mapping", "wrong_review_identity"])
def test_raw_receipt_rejects_inexact_authoritative_line_mapping(pg, work, source, malformed):
    opened = initialize(pg, work, source)
    s = ready_snapshot(opened, work)
    added = copy.deepcopy(s["lines"][0])
    added.update(id=str(uuid4()), origin="HUMAN", source_line_position=None)
    added["fields"] = {name: assertion(value["value"], value["state"]) for name, value in added["fields"].items()}
    s["lines"].append(added)
    saved = save(pg, work, source, opened, s)
    before = counts(pg, work.a)
    with Session(pg.runtime) as db:
        with pytest.raises(DBAPIError):
            _raw_pending_promotion(db, work, source, saved, malformed=malformed)
            db.commit()
        db.rollback()
    assert counts(pg, work.a) == before


def test_reopen_correct_and_no_change_preserves_versions(pg, work, source):
    saved = save(pg, work, source, initialize(pg, work, source))
    first = promote(pg, work, source, saved)
    with Session(pg.runtime) as db:
        state = review.read_review(db, tenant=work.a, document_id=source[0])
        reopened = review.reopen_review(db, tenant=work.a, document_id=source[0], payload=ReopenReview(expected_invoice_row_version=1), expected=state["row_version"], key="reopen")
    with pytest.raises(review.ReviewError, match="NO_CHANGES"):
        promote(pg, work, source, reopened, key="unchanged", expected_invoice=1)
    s = copy.deepcopy(reopened["revision"]["snapshot"])
    s["headers"]["total"] = assertion("201.00")
    revised = save(pg, work, source, reopened, s, key="correct-again")
    second = promote(pg, work, source, revised, key="second", expected_invoice=1)
    assert second["invoice_id"] == first["invoice_id"] and second["predecessor_version_id"] == first["invoice_version_id"]
    with Session(pg.runtime) as db:
        establish_validated_tenant_context(db, work.a.organization_id)
        assert db.get(InvoiceVersion, UUID(first["invoice_version_id"])).total == 200
        assert db.get(InvoiceVersion, UUID(second["invoice_version_id"])).version_number == 2


def test_human_source_citation_is_not_machine_evidence(pg, work, source):
    opened = initialize(pg, work, source)
    before = machine_snapshot(pg, work.a)
    s = ready_snapshot(opened, work)
    value = assertion("200.00")
    value.update(basis="HUMAN_SOURCE_READING", citation={"document_id": str(source[0]), "page": 1, "box": [0.05, 0.4, 0.95, 0.5], "text": "Total: 200.00"})
    s["headers"]["total"] = value
    saved = save(pg, work, source, opened, s)
    promote(pg, work, source, saved)
    assert saved["revision"]["snapshot"]["headers"]["total"]["basis"] == "HUMAN_SOURCE_READING"
    assert machine_snapshot(pg, work.a)["evidence_anchors"] == before["evidence_anchors"]


def test_tiny_source_coordinates_have_identical_database_canonical_retry_identity(pg, work, source):
    opened = initialize(pg, work, source)
    s = ready_snapshot(opened, work)
    value = assertion("200.00")
    value.update(basis="HUMAN_SOURCE_READING", citation={"document_id": str(source[0]), "page": 1,
        "box": [-0.0, 0.0000001, 1.0, 1.0], "text": "Total: 200.00"})
    s["headers"]["total"] = value
    saved = save(pg, work, source, opened, s)
    normalized = ReviewSnapshot.model_validate(s).model_dump(mode="json")
    assert saved["revision"]["snapshot_sha256"] == fingerprint(normalized)
    assert save(pg, work, source, opened, s)["revision"]["id"] == saved["revision"]["id"]


def test_exact_machine_18450_human_18540_chain(pg, work):
    from tests.understanding_documents import TEXT, pdf
    from app.understanding.contract import Page
    from app.understanding.extraction import TextLine, extract
    printed = tuple("Total: 18540.00" if line.startswith("Total:") else line for line in TEXT)
    # Deliberately simulate a misread observation of the actual printed total.
    lines = tuple("Total: 18450.00" if line.startswith("Total:") else line for line in TEXT)
    result = release(pg, work, content=pdf((printed,)))
    c = claim(pg)
    observed = extract([TextLine(1, t, (.05, .01 + n * .05, .95, .05 + n * .05)) for n, t in enumerate(lines)], [Page(number=1, method="DIGITAL_TEXT")], provider="SYNTHETIC")
    finish(pg, c, observed)
    source = UUID(result["attachments"][0]["document_id"]), c.run_id
    opened = initialize(pg, work, source)
    assert opened["revision"]["snapshot"]["headers"]["total"]["value"] == "18450.00"
    s = ready_snapshot(opened, work)
    s["headers"]["total"] = assertion("18540.00")
    saved = save(pg, work, source, opened, s)
    receipt = promote(pg, work, source, saved)
    with Session(pg.runtime) as db:
        establish_validated_tenant_context(db, work.a.organization_id)
        assert db.get(InvoiceVersion, UUID(receipt["invoice_version_id"])).total == 18540
    assert next(f for f in machine_snapshot(pg, work.a)["extraction_fields"] if f["field_name"] == "total" and f["line_position"] is None)["normalized_value_json"] == "18450.00"


@pytest.mark.parametrize("classification", ["UNKNOWN", "SUPPORTING_DOCUMENT", "OTHER"])
def test_noninvoice_machine_can_be_reclassified_without_fabricated_fields(pg, work, classification):
    from app.understanding.contract import Understanding, Page
    result = release(pg, work)
    c = claim(pg)
    finish(pg, c, Understanding(classification=classification, outcome="NEEDS_REVIEW" if classification == "UNKNOWN" else "CANDIDATES",
        code="DOCUMENT_REVIEW_REQUIRED" if classification == "UNKNOWN" else "CANDIDATES_READY", provider="SYNTHETIC", pages=(Page(number=1, method="DIGITAL_TEXT"),)))
    source = UUID(result["attachments"][0]["document_id"]), c.run_id
    opened = initialize(pg, work, source)
    assert not opened["machine"]["headers"]
    s = ready_snapshot(opened, work)
    s["classification"] = "INVOICE"
    saved = save(pg, work, source, opened, s)
    promote(pg, work, source, saved)
    assert machine_snapshot(pg, work.a)["extraction_fields"] == []


def test_multiple_invoice_attempt_cannot_be_overridden_by_checkbox(pg, work):
    from app.understanding.contract import Understanding, Page
    result = release(pg, work)
    c = claim(pg)
    finish(pg, c, Understanding(classification="INVOICE", outcome="NEEDS_REVIEW", code="MULTIPLE_DOCUMENTS", provider="SYNTHETIC", pages=(Page(number=1, method="DIGITAL_TEXT"),)))
    source = UUID(result["attachments"][0]["document_id"]), c.run_id
    opened = initialize(pg, work, source)
    s = ready_snapshot(opened, work)
    s["multiple_invoices"] = False
    saved = save(pg, work, source, opened, s)
    assert "MULTIPLE_INVOICES" in saved["readiness"]["blockers"]
    with pytest.raises(review.ReviewError, match="NOT_READY"):
        promote(pg, work, source, saved)


def test_edit_exclude_add_lines_and_order(pg, work, source):
    from app.domain.review_facts import LINE_COLUMNS
    opened = initialize(pg, work, source)
    s = ready_snapshot(opened, work)
    machine_id = s["lines"][0]["id"]
    s["lines"][0]["disposition"] = "EXCLUDED_BY_HUMAN"
    human_id = str(uuid4())
    fields = {name: assertion(None) for name in LINE_COLUMNS}
    fields.update(description=assertion("Synthetic missed line"), quantity=assertion("2.500000"), unit_price=assertion("80.000000"), total=assertion("200.00"), tax_rate=assertion("0"), po_reference=assertion("PO-SYNTHETIC"))
    s["lines"].append(dict(id=human_id, origin="HUMAN", source_line_position=None, baseline_line_id=None, disposition="INCLUDED", fields=fields))
    saved = save(pg, work, source, opened, s)
    receipt = promote(pg, work, source, saved)
    with Session(pg.runtime) as db:
        establish_validated_tenant_context(db, work.a.organization_id)
        lines = db.scalars(select(InvoiceLineVersion).where(InvoiceLineVersion.invoice_version_id == UUID(receipt["invoice_version_id"]))).all()
        assert len(lines) == 1 and lines[0].line_position == 1 and lines[0].po_reference == "PO-SYNTHETIC"
        p = db.get(DocumentPromotion, UUID(receipt["id"]))
        assert p.line_mapping[0]["review_line_id"] == human_id
    assert saved["revision"]["snapshot"]["lines"][0]["id"] == machine_id


def test_material_unresolved_line_blocks(pg, work, source):
    opened = initialize(pg, work, source)
    s = ready_snapshot(opened, work)
    s["lines"][0]["disposition"] = "UNRESOLVED"
    saved = save(pg, work, source, opened, s)
    assert "UNRESOLVED_MACHINE_LINE" in saved["readiness"]["blockers"]


def test_empty_human_line_cannot_become_authoritative(pg, work, source):
    from app.domain.review_facts import LINE_COLUMNS
    opened = initialize(pg, work, source)
    s = ready_snapshot(opened, work)
    s["lines"].append(dict(id=str(uuid4()), origin="HUMAN", source_line_position=None, baseline_line_id=None,
        disposition="INCLUDED", fields={name: assertion(None) for name in LINE_COLUMNS}))
    saved = save(pg, work, source, opened, s)
    assert any(code.endswith(":EMPTY_LINE") for code in saved["readiness"]["blockers"])
    with pytest.raises(review.ReviewError, match="NOT_READY"): promote(pg, work, source, saved)


def _second_human(pg, work):
    from app.services.authorization import TenantContext
    usr, member = uuid4(), uuid4()
    with pg.migration.begin() as c:
        c.execute(text("INSERT INTO users(id,organization_id,email) VALUES (:id,:org,:email)"), {"id": usr, "org": work.a.organization_id, "email": str(usr) + "@example.test"})
        c.execute(text("INSERT INTO organization_memberships(id,organization_id,user_id,status) VALUES (:id,:org,:usr,'ACTIVE')"), {"id": member, "org": work.a.organization_id, "usr": usr})
        c.execute(text("INSERT INTO membership_role_assignments(id,organization_id,membership_id,role_id) SELECT :id,:org,:member,role_id FROM membership_role_assignments a JOIN organization_memberships m ON m.id=a.membership_id WHERE m.user_id=:usr AND m.organization_id=:org LIMIT 1"),
            {"id": uuid4(), "org": work.a.organization_id, "member": member, "usr": work.a.user_id})
    return TenantContext(work.a.organization_id, usr)


@pytest.mark.parametrize("operation", ["save", "promote"])
def test_two_humans_on_distinct_backends_have_one_winner(pg, work, source, operation):
    opened = initialize(pg, work, source)
    baseline = save(pg, work, source, opened) if operation == "promote" else opened
    second = _second_human(pg, work)
    barrier = Barrier(2)
    def run(tenant, index):
        with Session(pg.runtime) as db:
            pid = db.scalar(text("SELECT pg_backend_pid()"))
            barrier.wait(timeout=10)
            try:
                if operation == "promote":
                    review.promote_review(db, tenant=tenant, document_id=source[0],
                        payload=PromoteReview(review_revision_id=UUID(baseline["revision"]["id"]), reason="Synthetic reviewer decision"), expected=baseline["row_version"], key="race-" + str(index))
                else:
                    review.save_review(db, tenant=tenant, document_id=source[0],
                        payload=SaveReview(source_attempt_id=source[1], snapshot=ReviewSnapshot.model_validate(ready_snapshot(baseline, work))), expected=baseline["row_version"], key="race-" + str(index))
                return pid, 200
            except review.ReviewError as error:
                return pid, error.status
    with ThreadPoolExecutor(max_workers=2) as pool:
        a = pool.submit(run, work.a, 1)
        b = pool.submit(run, second, 2)
        results = [a.result(timeout=20), b.result(timeout=20)]
    assert results[0][0] != results[1][0]
    assert sorted(status for pid, status in results) == [200, 412]
    assert counts(pg, work.a)["invoices"] == (1 if operation == "promote" else 0)


def test_commit_ack_loss_recovers_original_receipt(pg, work, source, monkeypatch):
    saved = save(pg, work, source, initialize(pg, work, source))
    with Session(pg.runtime) as db:
        actual_commit = db.commit
        def lost_ack():
            actual_commit()
            raise ConnectionError("SYNTHETIC_ACK_LOST")
        monkeypatch.setattr(db, "commit", lost_ack)
        with pytest.raises(ConnectionError, match="ACK_LOST"):
            review.promote_review(db, tenant=work.a, document_id=source[0],
                payload=PromoteReview(review_revision_id=UUID(saved["revision"]["id"]), reason="Reviewed printed invoice facts"), expected=saved["row_version"], key="promote")
    receipt = promote(pg, work, source, saved)
    assert counts(pg, work.a)["invoice_versions"] == 1
    assert promote(pg, work, source, saved) == receipt


def test_driver_commit_ack_loss_is_uncertain_and_retry_reuses_receipt(pg, work, source, monkeypatch):
    from sqlalchemy.exc import OperationalError
    saved = save(pg, work, source, initialize(pg, work, source))
    with Session(pg.runtime) as db:
        commit = db.commit
        def lost_ack():
            commit()
            raise OperationalError("COMMIT", {}, ConnectionError("SYNTHETIC_ACK_LOST"), connection_invalidated=True)
        monkeypatch.setattr(db, "commit", lost_ack)
        with pytest.raises(review.ReviewError) as uncertain:
            review.promote_review(db, tenant=work.a, document_id=source[0],
                payload=PromoteReview(review_revision_id=UUID(saved["revision"]["id"]), reason="Reviewed printed invoice facts"), expected=saved["row_version"], key="promote")
        assert uncertain.value.status == 503 and uncertain.value.code == "REVIEW_RESULT_UNCERTAIN"
    first = promote(pg, work, source, saved)
    assert promote(pg, work, source, saved) == first and counts(pg, work.a)["invoice_versions"] == 1


@pytest.mark.parametrize("stage", ["invoices", "invoice_versions", "invoice_line_versions", "document_links", "document_promotions", "audit_events", "invoice_pointer", "review_pointer"])
def test_every_promotion_stage_rolls_back_atomically(pg, work, source, stage):
    saved = save(pg, work, source, initialize(pg, work, source))
    before = counts(pg, work.a)
    prefix = "UPDATE invoices SET" if stage == "invoice_pointer" else "UPDATE document_reviews SET" if stage == "review_pointer" else "INSERT INTO " + stage + " "
    def fail(connection, cursor, statement, parameters, context, executemany):
        if statement.startswith(prefix):
            raise RuntimeError("SYNTHETIC_FAULT")
    event.listen(pg.runtime, "after_cursor_execute", fail)
    try:
        with pytest.raises(RuntimeError, match="SYNTHETIC_FAULT"):
            promote(pg, work, source, saved)
    finally:
        event.remove(pg.runtime, "after_cursor_execute", fail)
    assert counts(pg, work.a) == before


def _raw_save(pg, work, source, opened, snapshot, **changes):
    """Bypass Pydantic/service validation to exercise the actual DB guard."""
    from app.audit.service import record_audit_event
    with Session(pg.runtime) as db:
        establish_validated_tenant_context(db, work.a.organization_id)
        actor = changes.get("actor_user_id", work.a.user_id)
        member = db.scalar(text("SELECT id FROM organization_memberships WHERE user_id=:usr AND organization_id=:org"), {"usr": work.a.user_id, "org": work.a.organization_id})
        revision_id = uuid4()
        audit = record_audit_event(db, organization_id=work.a.organization_id, actor_user_id=actor,
            event_type="document.review_save", entity_type="document_review_revision", entity_id=revision_id)
        db.flush()
        db.execute(text("INSERT INTO document_review_revisions(id,organization_id,document_id,review_id,revision_number,predecessor_id,source_attempt_id,baseline_version_id,actor_user_id,membership_id,operation,expected_row_version,idempotency_key,snapshot,audit_event_id) VALUES (:id,:org,:doc,:head,2,:previous,:attempt,:baseline,:usr,:member,'SAVE',:expected,:key,CAST(:snapshot AS jsonb),:audit)"),
            dict(id=revision_id, org=work.a.organization_id, doc=source[0], head=UUID(opened["review_id"]), previous=UUID(opened["revision"]["id"]),
                attempt=changes.get("source_attempt_id", source[1]), baseline=changes.get("baseline_version_id"), usr=actor, member=member,
                expected=opened["row_version"], key=str(uuid4()), snapshot=json.dumps(snapshot), audit=audit.id))
        db.commit()


@pytest.mark.parametrize("attack", ["unknown_snapshot_key", "unknown_value_key", "unknown_line_key", "null_disposition", "wrong_vendor", "wrong_actor", "wrong_attempt", "wrong_baseline", "wrong_candidate", "wrong_evidence", "wrong_citation_document", "wrong_citation_page", "wrong_citation_box"])
def test_raw_sql_snapshot_reference_forgery_is_rejected(pg, work, source, attack):
    opened = initialize(pg, work, source)
    s = ready_snapshot(opened, work)
    changes = {}
    if attack == "unknown_snapshot_key": s["provider_dump"] = {"opaque": True}
    elif attack == "unknown_value_key": s["headers"]["total"]["metadata"] = {}
    elif attack == "unknown_line_key": s["lines"][0]["metadata"] = {}
    elif attack == "null_disposition": s["lines"][0]["disposition"] = None
    elif attack == "wrong_vendor": s["vendor_id"] = str(work.other_vendor_id)
    elif attack == "wrong_actor": changes["actor_user_id"] = work.b.user_id
    elif attack == "wrong_attempt": changes["source_attempt_id"] = uuid4()
    elif attack == "wrong_baseline": changes["baseline_version_id"] = uuid4()
    elif attack == "wrong_candidate": s["headers"]["total"]["source_field_id"] = str(uuid4())
    elif attack == "wrong_evidence": s["headers"]["total"]["evidence_ids"] = [str(uuid4())]
    else:
        value = assertion("200.00")
        value.update(basis="HUMAN_SOURCE_READING", citation=dict(document_id=str(source[0]), page=1, box=[0, 0, 1, 1], text="Synthetic source reading"))
        if attack == "wrong_citation_document": value["citation"]["document_id"] = str(uuid4())
        elif attack == "wrong_citation_page": value["citation"]["page"] = 2
        else: value["citation"]["box"] = [0, 0, 2, 1]
        s["headers"]["total"] = value
    with pytest.raises(DBAPIError):
        _raw_save(pg, work, source, opened, s, **changes)
    assert counts(pg, work.a)["document_review_revisions"] == 1


@pytest.mark.parametrize("contamination", ["owner", "superuser", "bypassrls", "membership", "schema_create", "worker_grant", "rls", "database_owner", "extra_head_update", "worker_login_grant", "api_role_member", "extra_policy"])
def test_authority_contamination_fails_closed(pg, work, source, contamination):
    changes = {
        "owner": ("ALTER TABLE document_reviews OWNER TO postgres", "ALTER TABLE document_reviews OWNER TO ap_employee_migration"),
        "superuser": ("ALTER ROLE ap_employee_user SUPERUSER", "ALTER ROLE ap_employee_user NOSUPERUSER"),
        "bypassrls": ("ALTER ROLE ap_employee_user BYPASSRLS", "ALTER ROLE ap_employee_user NOBYPASSRLS"),
        "membership": ("GRANT ap_employee_migration TO ap_employee_user", "REVOKE ap_employee_migration FROM ap_employee_user"),
        "schema_create": ("GRANT CREATE ON SCHEMA public TO ap_employee_user", "REVOKE CREATE ON SCHEMA public FROM ap_employee_user"),
        "worker_grant": ("GRANT SELECT ON document_reviews TO ap_employee_worker", "REVOKE SELECT ON document_reviews FROM ap_employee_worker"),
        "rls": ("ALTER TABLE document_reviews NO FORCE ROW LEVEL SECURITY", "ALTER TABLE document_reviews FORCE ROW LEVEL SECURITY"),
        "database_owner": ("ALTER DATABASE ap_employee_test OWNER TO postgres", "ALTER DATABASE ap_employee_test OWNER TO ap_employee_migration"),
        "extra_head_update": ("GRANT UPDATE(document_id) ON document_reviews TO ap_employee_user", "REVOKE UPDATE(document_id) ON document_reviews FROM ap_employee_user"),
        "worker_login_grant": ("GRANT SELECT ON document_reviews TO ap_employee_worker_test_a", "REVOKE SELECT ON document_reviews FROM ap_employee_worker_test_a"),
        "api_role_member": ("GRANT ap_employee_user TO ap_employee_worker_test_a", "REVOKE ap_employee_user FROM ap_employee_worker_test_a"),
        "extra_policy": ("CREATE POLICY unexpected_allow ON document_reviews USING(true)", "DROP POLICY unexpected_allow ON document_reviews"),
    }
    engine = create_engine(pg.urls["TEST_ADMIN_DATABASE_URL"], hide_parameters=True)
    change, restore = changes[contamination]
    try:
        with engine.begin() as c: c.execute(text(change))
        with Session(pg.runtime) as db:
            with pytest.raises(review.ReviewError) as denied:
                review.initialize_review(db, tenant=work.a, document_id=source[0], payload=InitializeReview(source_attempt_id=source[1]), key="contaminated")
            assert denied.value.status == 503
    finally:
        with engine.begin() as c: c.execute(text(restore))
        engine.dispose()


@pytest.mark.parametrize("key", ["TEST_WORKER_A_DATABASE_URL", "TEST_WORKER_A2_DATABASE_URL", "TEST_WORKER_B_DATABASE_URL", "TEST_WORKER_UNMAPPED_DATABASE_URL"])
def test_no_worker_can_promote_or_write_review(pg, work, source, key):
    engine = create_engine(pg.urls[key], hide_parameters=True)
    try:
        for sql in ("SELECT public.review_runtime()", "INSERT INTO document_reviews(id,organization_id,document_id,current_revision_id) VALUES (:id,:org,:doc,:id)", "INSERT INTO invoice_line_versions(id,organization_id,invoice_version_id,line_position) VALUES (:id,:org,:id,1)"):
            with engine.begin() as c:
                with pytest.raises(DBAPIError):
                    c.execute(text(sql), {"id": uuid4(), "org": work.a.organization_id, "doc": source[0]})
    finally:
        engine.dispose()


def test_current_release_without_promotion_does_not_allow_link(pg, work, source):
    with Session(pg.runtime) as db:
        establish_validated_tenant_context(db, work.a.organization_id)
        with pytest.raises(DBAPIError, match="REVIEW_CANONICAL_LINK_AUTHORITY"):
            db.execute(text("INSERT INTO document_links(id,organization_id,document_id,invoice_id,created_by_actor_type,created_by_user_id) VALUES (:id,:org,:doc,:invoice,'HUMAN',:usr)"),
                {"id": uuid4(), "org": work.a.organization_id, "doc": source[0], "invoice": uuid4(), "usr": work.a.user_id})


def test_populated_downgrade_refuses_and_preserves_history(pg, work, source):
    initialize(pg, work, source)
    before = counts(pg, work.a)
    with pytest.raises(RuntimeError, match="protected human review"):
        command.downgrade(pg.config, PREVIOUS)
    assert counts(pg, work.a) == before


@pytest.fixture
def client(pg, work):
    from fastapi.testclient import TestClient
    from app.main import app
    from app.db.session import get_db, get_audit_db
    from app.core.config import Settings, get_settings
    from app.storage.dependencies import get_document_storage
    def session():
        with Session(pg.runtime) as db:
            yield db
    app.dependency_overrides[get_db] = session
    app.dependency_overrides[get_audit_db] = session
    app.dependency_overrides[get_settings] = lambda: Settings(_env_file=None, app_environment="testing", database_url="sqlite+pysqlite://", development_auth_enabled=True)
    app.dependency_overrides[get_document_storage] = lambda: work.storage
    try:
        with TestClient(app) as c:
            yield c
    finally:
        app.dependency_overrides.clear()


def api_headers(work, **extra):
    return {"X-User-ID": str(work.a.user_id), "X-Organization-ID": str(work.a.organization_id), **extra}


def url(work, source):
    return f"/api/v1/organizations/{work.a.organization_id}/documents/{source[0]}/review"


def test_api_complete_review_history_and_version_flow(pg, work, source, client):
    headers = api_headers(work)
    initial = client.get(url(work, source), headers=headers)
    assert initial.status_code == 200 and initial.json()["revision"] is None
    assert initial.headers["cache-control"] == "private, no-store"
    opened = client.post(url(work, source), headers=api_headers(work, **{"Idempotency-Key": "open"}), json={"source_attempt_id": str(source[1])})
    assert opened.status_code == 200, opened.json()
    assert opened.headers["etag"] == '"1"'
    payload = {"source_attempt_id": str(source[1]), "snapshot": ready_snapshot(opened.json(), work)}
    saved = client.put(url(work, source), headers=api_headers(work, **{"If-Match": '"1"', "Idempotency-Key": "save"}), json=payload)
    assert saved.status_code == 200, saved.json()
    promotion_body = {"review_revision_id": saved.json()["revision"]["id"], "reason": "Synthetic human acceptance"}
    promote_headers = api_headers(work, **{"If-Match": '"2"', "Idempotency-Key": "promote"})
    receipt = client.post(url(work, source) + "/promote", headers=promote_headers, json=promotion_body)
    assert receipt.status_code == 200, receipt.json()
    assert client.post(url(work, source) + "/promote", headers=promote_headers, json=promotion_body).json() == receipt.json()
    state = client.get(url(work, source), headers=headers).json()
    assert state["state"] == "PROMOTED" and state["can_reopen"]
    history = client.get(url(work, source) + "/revisions", headers=headers)
    assert len(history.json()) == 2 and history.json()[0]["promotion"]["id"] == receipt.json()["id"]
    version = client.get(f"/api/v1/organizations/{work.a.organization_id}/invoices/{receipt.json()['invoice_id']}/versions/{receipt.json()['invoice_version_id']}", headers=headers)
    assert version.status_code == 200 and version.json()["version_number"] == 1
    queue = client.get(f"/api/v1/organizations/{work.a.organization_id}/document-reviews", headers=headers)
    assert queue.status_code == 200 and queue.json()["items"][0]["state"] == "PROMOTED"


def _existing_target(pg, work, *, tenant=None):
    from datetime import date
    from decimal import Decimal
    from app.domain.enums import InvoiceStatus
    from app.services.invoice import _create_invoice_records
    tenant = tenant or work.a
    with Session(pg.runtime) as db:
        establish_validated_tenant_context(db, tenant.organization_id)
        invoice = _create_invoice_records(db, organization_id=tenant.organization_id, actor_user_id=tenant.user_id,
            vendor_id=work.vendor_id if tenant == work.a else work.other_vendor_id, invoice_number="OLD-ENTRY",
            invoice_date=date(2026, 10, 25), currency="INR", subtotal=None, tax=None, total=Decimal("200.00"))
        invoice.status = InvoiceStatus.NEEDS_REVIEW
        db.commit()
        return invoice.id


def _change_target(pg, work, target):
    from datetime import date
    from decimal import Decimal
    from app.services.invoice import update_invoice_after_review
    with Session(pg.runtime) as db:
        establish_validated_tenant_context(db, work.a.organization_id)
        return update_invoice_after_review(db, organization_id=work.a.organization_id, actor_user_id=work.a.user_id,
            invoice_id=target, vendor_id=work.vendor_id, invoice_number="CONCURRENT-CORRECTION",
            invoice_date=date(2026, 10, 25), currency="INR", subtotal=None, tax=None, total=Decimal("201.00"),
            reason="Synthetic concurrent correction", expected_row_version=1).current_version_id


@pytest.mark.parametrize("token_case,status", [("valid", 200), ("missing", 428), ("wrong", 412), ("stale", 412)])
def test_api_selected_existing_target_projects_and_requires_its_token(pg, work, source, client, token_case, status):
    target = _existing_target(pg, work)
    opened_response = client.post(url(work, source), headers=api_headers(work, **{"Idempotency-Key": "open"}),
        json={"source_attempt_id": str(source[1]), "target_invoice_id": str(target)})
    assert opened_response.status_code == 200, opened_response.json()
    opened = opened_response.json()
    assert opened["invoice_id"] is None
    assert opened["target_invoice_id"] == str(target) and opened["target_invoice_row_version"] == 1
    assert opened["revision"]["baseline_version_id"] == opened["target_invoice_current_version_id"]
    saved = save(pg, work, source, opened)
    assert saved["invoice_id"] is None and saved["target_invoice_row_version"] == 1
    body = {"review_revision_id": saved["revision"]["id"], "reason": "Reviewed existing target"}
    if token_case != "missing": body["expected_invoice_row_version"] = saved["target_invoice_row_version"] + (1 if token_case == "wrong" else 0)
    if token_case == "stale": _change_target(pg, work, target)
    response = client.post(url(work, source) + "/promote", headers=api_headers(work,
        **{"Idempotency-Key": "promote", "If-Match": f'"{saved["row_version"]}"'}), json=body)
    assert response.status_code == status, response.json()
    if token_case == "valid":
        assert response.json()["invoice_id"] == str(target)
        with Session(pg.runtime) as db:
            establish_validated_tenant_context(db, work.a.organization_id)
            assert db.get(InvoiceVersion, UUID(response.json()["invoice_version_id"])).version_number == 2
    else:
        assert counts(pg, work.a)["document_promotions"] == 0
        assert client.get(url(work, source), headers=api_headers(work)).json()["invoice_id"] is None


def test_api_stale_existing_target_requires_explicit_baseline_reconciliation(pg, work, source, client):
    target = _existing_target(pg, work)
    with Session(pg.runtime) as db:
        opened = review.initialize_review(db, tenant=work.a, document_id=source[0],
            payload=InitializeReview(source_attempt_id=source[1], target_invoice_id=target), key="open")
    saved = save(pg, work, source, opened)
    current_id = _change_target(pg, work, target)
    latest = client.get(url(work, source), headers=api_headers(work)).json()
    assert latest["target_invoice_baseline_stale"] and latest["can_reconcile_target"]
    assert latest["target_invoice_current_version_id"] == str(current_id)
    # Even the freshly loaded token cannot silently replace the saved baseline.
    with pytest.raises(review.ReviewError) as stale:
        promote(pg, work, source, saved, expected_invoice=latest["target_invoice_row_version"])
    assert stale.value.status == 412
    response = client.post(url(work, source) + "/reopen", headers=api_headers(work,
        **{"Idempotency-Key": "reconcile", "If-Match": f'"{latest["row_version"]}"'}),
        json={"expected_invoice_row_version": latest["target_invoice_row_version"]})
    assert response.status_code == 200, response.json()
    reopened = response.json()
    assert reopened["invoice_id"] is None and not reopened["target_invoice_baseline_stale"]
    assert reopened["revision"]["baseline_version_id"] == str(current_id)
    corrected = ready_snapshot(reopened, work)
    corrected["headers"]["total"] = assertion("202.00")
    saved = save(pg, work, source, reopened, corrected, key="save-reconciled")
    receipt = promote(pg, work, source, saved, expected_invoice=saved["target_invoice_row_version"], key="reconciled-promotion")
    with Session(pg.runtime) as db:
        establish_validated_tenant_context(db, work.a.organization_id)
        assert db.get(InvoiceVersion, UUID(receipt["invoice_version_id"])).version_number == 3


@pytest.mark.parametrize("denial", ["cross_tenant", "permission_revoked", "entity_mismatch"])
def test_api_selected_target_does_not_leak_unauthorized_concurrency_data(pg, work, source, client, denial):
    target = _existing_target(pg, work, tenant=work.b if denial == "cross_tenant" else work.a)
    request = dict(source_attempt_id=str(source[1]), target_invoice_id=str(target))
    headers = api_headers(work, **{"Idempotency-Key": "open"})
    if denial == "cross_tenant":
        response = client.post(url(work, source), headers=headers, json=request)
        assert response.status_code == 404 and "target_invoice_row_version" not in response.json()
        return
    opened_response = client.post(url(work, source), headers=headers, json=request)
    assert opened_response.status_code == 200, opened_response.json()
    if denial == "permission_revoked":
        with pg.migration.begin() as c:
            c.execute(text("DELETE FROM role_permissions WHERE permission_id=(SELECT id FROM permissions WHERE code='invoice.read') AND role_id IN (SELECT a.role_id FROM membership_role_assignments a JOIN organization_memberships m ON m.id=a.membership_id WHERE m.user_id=:usr AND m.organization_id=:org)"), {"usr": work.a.user_id, "org": work.a.organization_id})
        response = client.get(url(work, source), headers=api_headers(work))
        assert response.status_code == 403 and "target_invoice_row_version" not in response.json()
    else:
        s = ready_snapshot(opened_response.json(), work)
        entity = uuid4()
        with pg.migration.begin() as c:
            c.execute(text("INSERT INTO legal_entities(id,organization_id,name,status) VALUES (:id,:org,'Synthetic entity','ACTIVE')"), {"id": entity, "org": work.a.organization_id})
            c.execute(text("INSERT INTO membership_legal_entity_scopes(id,organization_id,membership_id,legal_entity_id) SELECT :id,:org,id,:entity FROM organization_memberships WHERE user_id=:usr AND organization_id=:org"), {"id": uuid4(), "org": work.a.organization_id, "usr": work.a.user_id, "entity": entity})
        work.cleanup_entities = [entity]
        s["legal_entity_id"] = str(entity)
        response = client.put(url(work, source), headers=api_headers(work, **{"If-Match": '"1"', "Idempotency-Key": "save"}), json={"source_attempt_id": str(source[1]), "snapshot": s})
        assert response.status_code == 409 and "target_invoice_row_version" not in response.json()


@pytest.mark.parametrize("tag,status", [(None, 428), ('W/"1"', 400), ('*', 400), ('1', 400), ('"0"', 400), ('"1", "2"', 400), ('"2"', 412)])
def test_api_strong_review_token_contract(pg, work, source, client, tag, status):
    opened = initialize(pg, work, source)
    headers = api_headers(work, **{"Idempotency-Key": "save"})
    if tag is not None: headers["If-Match"] = tag
    response = client.put(url(work, source), headers=headers, json={"source_attempt_id": str(source[1]), "snapshot": ready_snapshot(opened, work)})
    assert response.status_code == status, response.json()
    assert response.headers["cache-control"] == "private, no-store"
    assert counts(pg, work.a)["document_review_revisions"] == 1


def test_api_inactive_membership_denial_is_durable(pg, work, source, client):
    with pg.migration.begin() as c:
        c.execute(text("UPDATE organization_memberships SET status='INACTIVE' WHERE user_id=:usr AND organization_id=:org"), {"usr": work.a.user_id, "org": work.a.organization_id})
    response = client.post(url(work, source), headers=api_headers(work, **{"Idempotency-Key": "open"}), json={"source_attempt_id": str(source[1])})
    assert response.status_code == 403
    assert response.headers["cache-control"] == "private, no-store"
    with pg.migration.connect() as c:
        assert c.scalar(text("SELECT count(*) FROM audit_events WHERE organization_id=:org AND event_type='authorization.material_denied'"), {"org": work.a.organization_id}) == 1


def test_api_rejects_unknown_and_oversize_review_bodies_with_private_errors(pg, work, source, client):
    headers = api_headers(work, **{"Idempotency-Key": "open"})
    unknown = client.post(url(work, source), headers=headers,
        json={"source_attempt_id": str(source[1]), "unexpected": "value"})
    assert unknown.status_code == 422
    assert unknown.headers["cache-control"] == "private, no-store"
    oversized = client.post(url(work, source), headers=headers,
        json={"source_attempt_id": str(source[1]), "unexpected": "x" * (1152 * 1024)})
    assert oversized.status_code == 413
    assert oversized.headers["cache-control"] == "private, no-store"
    assert counts(pg, work.a)["document_reviews"] == 0


def test_cross_tenant_api_cannot_read_or_initialize_review(pg, work, source, client):
    headers = {"X-User-ID": str(work.b.user_id), "X-Organization-ID": str(work.b.organization_id), "Idempotency-Key": "attack"}
    target = f"/api/v1/organizations/{work.b.organization_id}/documents/{source[0]}/review"
    assert client.get(target, headers=headers).status_code == 404
    assert client.post(target, headers=headers, json={"source_attempt_id": str(source[1])}).status_code == 404


@pytest.mark.parametrize("scope", ["unscoped", "inactive", "cross_tenant", "scoped"])
def test_legal_entity_context_is_explicit_and_scoped(pg, work, source, scope):
    entity_id = uuid4()
    org = work.b.organization_id if scope == "cross_tenant" else work.a.organization_id
    with pg.migration.begin() as c:
        c.execute(text("INSERT INTO legal_entities(id,organization_id,name,status) VALUES (:id,:org,'Synthetic buyer entity',:status)"),
            {"id": entity_id, "org": org, "status": "INACTIVE" if scope == "inactive" else "ACTIVE"})
        if scope in {"scoped", "inactive"}:
            c.execute(text("INSERT INTO membership_legal_entity_scopes(id,organization_id,membership_id,legal_entity_id) SELECT :id,:org,id,:entity FROM organization_memberships WHERE organization_id=:org AND user_id=:usr"),
                {"id": uuid4(), "org": work.a.organization_id, "entity": entity_id, "usr": work.a.user_id})
    try:
        opened = initialize(pg, work, source)
        s = ready_snapshot(opened, work)
        s["legal_entity_id"] = str(entity_id)
        from app.services.authorization import AuthorizationDeniedError
        if scope == "scoped":
            saved = save(pg, work, source, opened, s)
            receipt = promote(pg, work, source, saved)
            with Session(pg.runtime) as db:
                establish_validated_tenant_context(db, work.a.organization_id)
                assert db.get(Invoice, UUID(receipt["invoice_id"])).legal_entity_id == entity_id
        else:
            with pytest.raises(AuthorizationDeniedError): save(pg, work, source, opened, s)
    finally:
        # Scope objects are fixture setup, removed only after invoice cleanup.
        work.cleanup_entities = getattr(work, "cleanup_entities", []) + [entity_id]


def test_historical_null_transaction_is_preserved_and_sealed(pg, work):
    # Restore the exact fixture revision (0031/0032/0033), not global source head.
    # This assertion function is reused by each accepted owner/head profile.
    with pg.migration.connect() as c:
        starting_revision = c.scalar(text("SELECT version_num FROM alembic_version"))
    command.downgrade(pg.config, PREVIOUS)
    invoice_id, version_id = uuid4(), uuid4()
    with pg.migration.begin() as c:
        c.execute(text("SELECT set_config('app.current_organization_id',:org,true)"), {"org": str(work.a.organization_id)})
        c.execute(text("INSERT INTO invoices(id,organization_id,vendor_id,status) VALUES (:id,:org,:vendor,'NEEDS_REVIEW')"), {"id": invoice_id, "org": work.a.organization_id, "vendor": work.vendor_id})
        c.execute(text("INSERT INTO invoice_versions(id,organization_id,invoice_id,version_number,origin,vendor_id,created_by_actor_type,created_by_user_id,total) VALUES (:id,:org,:invoice,1,'DIRECT_ENTRY',:vendor,'HUMAN',:usr,200.00)"),
            {"id": version_id, "org": work.a.organization_id, "invoice": invoice_id, "vendor": work.vendor_id, "usr": work.a.user_id})
        c.execute(text("UPDATE invoices SET current_version_id=:version WHERE id=:invoice"), {"version": version_id, "invoice": invoice_id})
    command.upgrade(pg.config, starting_revision)
    with Session(pg.runtime) as db:
        establish_validated_tenant_context(db, work.a.organization_id)
        v = db.get(InvoiceVersion, version_id)
        assert v.creation_transaction_id is None and v.supplier_printed_name is None and v.total == 200
        with pytest.raises(DBAPIError, match="VERSION_SEALED"):
            db.execute(text("INSERT INTO invoice_line_versions(id,organization_id,invoice_version_id,line_position) VALUES (:id,:org,:version,1)"), {"id": uuid4(), "org": work.a.organization_id, "version": version_id})


def test_m2_correction_copies_all_new_header_and_line_facts(pg, work, source):
    from app.domain.review_facts import PRINTED_HEADER_COLUMNS
    from app.services.invoice import update_invoice_after_review
    opened = initialize(pg, work, source)
    s = ready_snapshot(opened, work)
    s["headers"].update(payment_terms=assertion("Net 30"), due_date=assertion("2026-11-24"), rounding=assertion("-0.01"), irn=assertion("SYNTHETIC-IRN"))
    if s["lines"]:
        s["lines"][0]["fields"].update(tax_rate=assertion("18.000000"), po_reference=assertion("SYNTHETIC-PO"))
    saved = save(pg, work, source, opened, s)
    receipt = promote(pg, work, source, saved)
    with Session(pg.runtime) as db:
        establish_validated_tenant_context(db, work.a.organization_id)
        v = db.get(InvoiceVersion, UUID(receipt["invoice_version_id"]))
        original = {name: getattr(v, name) for name in PRINTED_HEADER_COLUMNS}
        updated = update_invoice_after_review(db, organization_id=work.a.organization_id, actor_user_id=work.a.user_id,
            invoice_id=UUID(receipt["invoice_id"]), vendor_id=work.vendor_id, invoice_number="HUMAN-CORRECTION-2", invoice_date=v.invoice_date,
            currency=v.currency, subtotal=v.subtotal, tax=v.tax, total=v.total, reason="Synthetic M2 correction", expected_row_version=1)
        new = db.get(InvoiceVersion, updated.current_version_id)
        assert original == {name: getattr(new, name) for name in PRINTED_HEADER_COLUMNS}
        copied = db.scalars(select(InvoiceLineVersion).where(InvoiceLineVersion.invoice_version_id == new.id)).all()
        assert all(line.tax_rate == 18 and line.po_reference == "SYNTHETIC-PO" for line in copied)


def test_exact_new_table_rls_acl_and_function_inventory(pg, work, source):
    initialize(pg, work, source)
    with pg.migration.connect() as c:
        rows = c.execute(text("SELECT relname,pg_get_userbyid(relowner),relrowsecurity,relforcerowsecurity FROM pg_class WHERE relnamespace='public'::regnamespace AND relname=ANY(:tables) ORDER BY relname"), {"tables": list(TABLES)}).all()
        assert rows == [(name, "ap_employee_migration", True, True) for name in sorted(TABLES)]
        for table in TABLES:
            assert c.scalar(text("SELECT has_table_privilege('ap_employee_user',:table,'SELECT') AND has_table_privilege('ap_employee_user',:table,'INSERT')"), {"table": table})
            assert not c.scalar(text("SELECT has_table_privilege('ap_employee_user',:table,'UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER')"), {"table": table})
            for role in ("ap_employee_worker", "ap_employee_execution_owner"):
                assert not c.scalar(text("SELECT has_table_privilege(:role,:table,'SELECT,INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER') OR has_any_column_privilege(:role,:table,'SELECT,INSERT,UPDATE,REFERENCES')"), {"role": role, "table": table})
        columns = c.scalars(text("SELECT attname FROM pg_attribute WHERE attrelid='document_reviews'::regclass AND attnum>0 AND NOT attisdropped AND has_column_privilege('ap_employee_user','document_reviews',attname,'UPDATE') ORDER BY attname")).all()
        assert columns == ["current_revision_id", "invoice_id", "row_version", "updated_at"]
        functions = c.execute(text("SELECT proname,prosecdef,pg_get_userbyid(proowner),has_function_privilege('public',oid,'EXECUTE') FROM pg_proc WHERE pronamespace='public'::regnamespace AND proname LIKE 'review_%' ORDER BY proname")).all()
        assert [row[0] for row in functions] == sorted(["review_canonical", "review_runtime", "review_authorize", "review_released", "review_header_columns", "review_line_columns", "review_keys", "review_validate_value", "review_validate_snapshot", "review_history_guard", "review_head_guard", "review_revision_complete", "review_version_seal", "review_line_seal", "review_fact_matches", "review_promotion_guard", "review_consequence_guard", "review_document_link_guard", "review_value_problem", "review_readiness"])
        assert all(tuple(row[1:]) == (False, "ap_employee_migration", False) for row in functions)
    with Session(pg.runtime) as db:
        assert all(db.scalar(text("SELECT count(*) FROM " + table)) == 0 for table in TABLES)
    with Session(pg.runtime) as db:
        establish_validated_tenant_context(db, work.b.organization_id)
        assert all(db.scalar(text("SELECT count(*) FROM " + table)) == 0 for table in TABLES)


@pytest.mark.parametrize("table", ["document_review_revisions", "document_promotions"])
@pytest.mark.parametrize("operation", ["UPDATE", "DELETE"])
def test_runtime_cannot_mutate_review_or_promotion_history(pg, work, source, table, operation):
    promote(pg, work, source, save(pg, work, source, initialize(pg, work, source)))
    with Session(pg.runtime) as db:
        establish_validated_tenant_context(db, work.a.organization_id)
        sql = f"UPDATE {table} SET actor_user_id=:usr" if operation == "UPDATE" else f"DELETE FROM {table}"
        with pytest.raises(DBAPIError): db.execute(text(sql), {"usr": work.a.user_id})


def test_invalid_document_invoice_pointer_fails_at_commit(pg, work, source):
    receipt = promote(pg, work, source, save(pg, work, source, initialize(pg, work, source)))
    with Session(pg.runtime) as db:
        establish_validated_tenant_context(db, work.a.organization_id)
        db.execute(text("UPDATE invoices SET current_version_id=NULL WHERE id=:id"), {"id": UUID(receipt["invoice_id"])})
        with pytest.raises(DBAPIError, match="INVALID_CURRENT_POINTER"): db.commit()


def test_unattached_valid_revision_cannot_commit(pg, work, source):
    opened = initialize(pg, work, source)
    with pytest.raises(DBAPIError, match="INCOMPLETE_REVISION"):
        _raw_save(pg, work, source, opened, ready_snapshot(opened, work))


def test_cross_document_candidate_and_evidence_references_fail_in_database(pg, work, source):
    opened = initialize(pg, work, source)
    release(pg, work, key="different-source")
    other = claim(pg)
    finish(pg, other)
    with Session(pg.runtime) as db:
        establish_validated_tenant_context(db, work.a.organization_id)
        other_field = db.execute(text("SELECT f.id,e.id FROM extraction_fields f JOIN evidence_anchors e ON e.extraction_field_id=f.id AND e.organization_id=f.organization_id WHERE f.understanding_run_id=:run AND f.field_name='total' AND f.line_position IS NULL LIMIT 1"), {"run": other.run_id}).one()
    for attack in ("field", "evidence", "attempt"):
        s = ready_snapshot(opened, work)
        changes = {}
        if attack == "field": s["headers"]["total"]["source_field_id"] = str(other_field[0])
        elif attack == "evidence": s["headers"]["total"]["evidence_ids"] = [str(other_field[1])]
        else: changes["source_attempt_id"] = other.run_id
        with pytest.raises(DBAPIError): _raw_save(pg, work, source, opened, s, **changes)


@pytest.mark.parametrize("field,value", [("total", "NaN"), ("total", "Infinity"), ("total", "-1.00"), ("total", "1.001"),
    ("total", "10000000000000000.00"), ("invoice_date", "2026-02-30"), ("currency", "UNKNOWN")])
def test_unrepresentable_required_facts_remain_review_problems(pg, work, source, field, value):
    opened = initialize(pg, work, source)
    s = ready_snapshot(opened, work)
    s["headers"][field] = assertion(value)
    saved = save(pg, work, source, opened, s)
    assert not saved["readiness"]["ready"]
    with pytest.raises(review.ReviewError, match="NOT_READY"): promote(pg, work, source, saved)
    assert counts(pg, work.a)["invoices"] == 0


def test_machine_basis_cannot_hide_a_changed_review_value(pg, work, source):
    opened = initialize(pg, work, source)
    s = ready_snapshot(opened, work)
    assert s["headers"]["total"]["basis"] == "MACHINE_CANDIDATE"
    s["headers"]["total"]["value"] = "18540.00"
    with pytest.raises(DBAPIError, match="REVIEW_MACHINE_VALUE"): _raw_save(pg, work, source, opened, s)


def test_promotion_same_key_different_intent_is_conflict(pg, work, source):
    saved = save(pg, work, source, initialize(pg, work, source))
    first = promote(pg, work, source, saved)
    with pytest.raises(review.ReviewError, match="IDEMPOTENCY_CONFLICT"):
        promote(pg, work, source, saved, reason="Different intent")
    assert promote(pg, work, source, saved) == first and counts(pg, work.a)["invoice_versions"] == 1


@pytest.mark.parametrize("boundary", ["before_commit", "after_commit"])
def test_real_process_disappearance_recovers_one_consequence(pg, work, source, boundary):
    import os
    import subprocess
    import sys
    saved = save(pg, work, source, initialize(pg, work, source))
    code = '''
import os,sys
from uuid import UUID
from tests.test_m4_intake_postgresql import safe_urls
safe_urls()
from sqlalchemy import create_engine,event
from sqlalchemy.orm import Session
from app.domain.document_review import DocumentPromotion
from app.schemas.document_review import PromoteReview
from app.services.authorization import TenantContext
from app.services.document_review import promote_review
engine=create_engine(os.environ['TEST_RUNTIME_DATABASE_URL'],hide_parameters=True)
with Session(engine) as db:
    if sys.argv[6]=='after_commit':
        commit=db.commit
        def disappear():
            commit()
            os._exit(42)
        db.commit=disappear
    else:
        def disappear(session,context):
            if any(isinstance(row,DocumentPromotion) for row in session.identity_map.values()):os._exit(43)
        event.listen(db,'after_flush_postexec',disappear)
    promote_review(db,tenant=TenantContext(UUID(sys.argv[1]),UUID(sys.argv[2])),document_id=UUID(sys.argv[3]),
        payload=PromoteReview(review_revision_id=UUID(sys.argv[4]),reason='Reviewed printed invoice facts'),expected=int(sys.argv[5]),key='promote')
'''
    environment = os.environ.copy()
    environment["DATABASE_URL"] = pg.urls["TEST_RUNTIME_DATABASE_URL"]
    process = subprocess.run([sys.executable, "-c", code, str(work.a.organization_id), str(work.a.user_id), str(source[0]),
        saved["revision"]["id"], str(saved["row_version"]), boundary], env=environment, capture_output=True, timeout=30)
    assert process.returncode == (42 if boundary == "after_commit" else 43)
    assert counts(pg, work.a)["invoice_versions"] == (1 if boundary == "after_commit" else 0)
    receipt = promote(pg, work, source, saved)
    assert promote(pg, work, source, saved) == receipt
    assert counts(pg, work.a)["invoice_versions"] == 1
