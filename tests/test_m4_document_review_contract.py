"""Source boundaries and exact schema/copy coverage for human review."""
import ast
import hashlib
from pathlib import Path
import subprocess

from alembic.config import Config
from alembic.script import ScriptDirectory
from app.db.base import Base
from app.domain.review_facts import HEADER_COLUMNS, LINE_COLUMNS, PRINTED_HEADER_COLUMNS

ROOT = Path(__file__).resolve().parents[1]
ACCEPTED = "8f3b33c8c31e2bcfac8097b1c021188063f15de0"
# Historical accepted hashes from a mixed LF/CRLF checkout; values stay frozen.
FROZEN_SHA256 = {
    "alembic/versions/0023_controlled_employee_runtime.py": "23e02373bd827da89c5679c2b06e45d64e3940bcc2443185d31a66cf155996de",
    "alembic/versions/0024_controlled_employee_execution_authority.py": "ec8e5ae3456b1ede2262322dcecbb8e929213ff71ae7e145761849056ca204e3",
    "alembic/versions/0025_controlled_employee_execution_state_authority.py": "9024407d59969b296faafbf104f818b038b27105a453c843abfbfbb5483ce579",
    "alembic/versions/0026_controlled_employee_failure_authority.py": "2d5a9f6faa91122462c18a7cd6595287fa9f15765d7aa2b51dd341f725ffab6b",
    "alembic/versions/0027_controlled_internal_outbox.py": "6c36e05130891b7d274d9894a6b2e09a6553e5366363cda955cda81da60c8efe",
    "alembic/versions/0028_canonical_quarantined_intake.py": "fa36f7aea68caa41ffac16e013d9e3570bfe1184b26c52958588af7ea404333b",
    "alembic/versions/0029_document_security.py": "e0a914fea4c90a3a0b650015fed7c6585ffc6045cd668cf4319c5fe43175c40e",
    "alembic/versions/0030_document_understanding.py": "03d52876c4b708b4dd99c06c3b52387972bd6c31759bd28208b4cab5fd227cd8",
    "alembic/versions/sql/0025_database_execution.sql": "ebb0e14eab9fae0edf94ad3eefe4d5b2cb0296afae6580a318ab2425143d999f",
    "alembic/versions/sql/0026_controlled_failure.sql": "8695284983e60705645687b779df33c912aba736673786c391a7792492a26a4e",
    "alembic/versions/sql/0026_executor.sql": "4755d195d68bea85e495b3ccfe5b76161e078ea329dd85e00938deda3d72e4ef",
    "alembic/versions/sql/0026_failure_schema.sql": "0e1f1d911dcee7af8d9c57fc7836353003a4d9d93af1a5f7e3b7461aa2f69039",
    "alembic/versions/sql/0026_generic_failure.sql": "3609d255c5ea2f3b617923a5943b0b411fcf61818eb41c4743d4242119f80294",
    "alembic/versions/sql/0026_recovery.sql": "135ba2746963276c97c7ca5cdf2cf45322a3ec4803a10a64c3108f638a53694b",
    "alembic/versions/sql/0027_internal_outbox.sql": "986921a51a66fa43d532572c0abcbdbef5276c3f5a2d6675cbd52f87bad0253e",
    "alembic/versions/sql/0027_outbox_schema.sql": "a6082bdba1d5f93073580d3e4b0206d853ed3ca77066170889068b4e159807f1",
    "alembic/versions/sql/0028_canonical_intake.sql": "0fedc8f051b001319f5940b6d894eb777635862b82d2e456c3cfe19554c44692",
    "alembic/versions/sql/0029_document_security.sql": "e81361d31659d06c6549519573ca2de84ec5e9c283d5dde20b1c7a2d405c8f53",
    "alembic/versions/sql/0029_document_security_down.sql": "065016ada4661b73d4c8d6b201804ef90b21d541f1756bb8d98bb0d82fe27bab",
    "alembic/versions/sql/0030_document_understanding.sql": "3a1b2d049f38a09b7a0ea313aceea85d268dff2c68734d70d5fc66cf3165eeb8",
    "alembic/versions/sql/0030_document_understanding_down.sql": "436eeeff2b222c0ed5a74f6e1e7a1a2b89aef0469f0e703abb9832a2b0ad3e8b"
}


def test_0033_is_the_single_source_head_with_exact_parent():
    script = ScriptDirectory.from_config(Config(str(ROOT / "alembic.ini")))
    assert script.get_heads() == ["0033_supported_email_machine_intake"]
    assert script.get_revision("0033_supported_email_machine_intake").down_revision == "0032_review_runtime_authority"
    assert script.get_revision("0032_review_runtime_authority").down_revision == "0031_trusted_review_promotion"
    assert script.get_revision("0031_trusted_review_promotion").down_revision == "0030_document_understanding"


def test_all_21_accepted_0023_through_0030_sources_remain_byte_identical():
    sources = sorted(p for p in (ROOT / "alembic/versions").rglob("*") if p.is_file()
        and p.suffix in {".py", ".sql"} and "0023" <= p.name[:4] <= "0030")
    assert len(sources) == 21
    for path in sources:
        original = subprocess.run(["git", "show", f"{ACCEPTED}:{path.relative_to(ROOT).as_posix()}"], cwd=ROOT, check=True, capture_output=True).stdout
        relative = path.relative_to(ROOT).as_posix()
        # Historical fingerprints mix LF and CRLF checkout representations.
        # Preserve exact content against those originals. The repair separately
        # pins all 46 raw hashes at its accepted clean-worktree checkpoint.
        lf = path.read_bytes().replace(b'\r\n', b'\n')
        assert FROZEN_SHA256[relative] in {
            hashlib.sha256(lf).hexdigest(),
            hashlib.sha256(lf.replace(b'\n', b'\r\n')).hexdigest(),
        }, relative
        assert path.read_bytes().replace(b'\r\n', b'\n') == original.replace(b'\r\n', b'\n'), relative


def test_printed_fact_maps_cover_actual_authoritative_columns_without_bank_authority():
    versions = Base.metadata.tables["invoice_versions"]
    lines = Base.metadata.tables["invoice_line_versions"]
    assert set(HEADER_COLUMNS.values()) <= set(versions.c.keys())
    assert set(LINE_COLUMNS.values()) == set(lines.c.keys()) - {"id", "organization_id", "invoice_version_id", "line_position", "created_at"}
    assert "bank_details" not in HEADER_COLUMNS
    assert not any("bank" in name for name in versions.c.keys())
    assert set(PRINTED_HEADER_COLUMNS) == set(HEADER_COLUMNS.values()) - {"invoice_number", "invoice_date", "currency", "subtotal", "tax", "total"}


def test_m2_line_copy_covers_every_authoritative_line_column():
    module = ast.parse((ROOT / "app/services/invoice.py").read_text(encoding="utf-8"))
    function = next(n for n in module.body if isinstance(n, ast.FunctionDef) and n.name == "_copy_invoice_version_lines")
    constructor = next(n for n in ast.walk(function) if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == "InvoiceLineVersion")
    assert {keyword.arg for keyword in constructor.keywords} == set(Base.metadata.tables["invoice_line_versions"].c.keys()) - {"id", "created_at"}
