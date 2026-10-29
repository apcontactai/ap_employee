"""Exact accepted repair sources and the reconciled Slice 5 migration chain."""
import hashlib
import json
from pathlib import Path
import subprocess

from alembic.config import Config
from alembic.script import ScriptDirectory


ROOT = Path(__file__).resolve().parents[1]


def test_all_accepted_sources_through_0031_match_raw_checkpoint_and_git():
    checkpoint = json.loads((ROOT / "docs/PRIMARY_AUTHORITY_REMEDIATION_FINGERPRINTS.json").read_text())
    sources = {p.relative_to(ROOT).as_posix(): p for p in (ROOT / "alembic/versions").rglob("*")
               if p.is_file() and p.suffix in {".py", ".sql"} and p.name[:4].isdigit() and p.name[:4] <= "0031"}
    assert set(sources) == set(checkpoint["accepted_raw_sources"])
    assert len(sources) == 46
    for name, path in sources.items():
        raw = path.read_bytes()
        assert hashlib.sha256(raw).hexdigest() == checkpoint["accepted_raw_sources"][name], name
        blob = subprocess.run(["git", "show", checkpoint["accepted_commit"] + ":" + name],
                              cwd=ROOT, capture_output=True, check=True).stdout
        assert raw.replace(b"\r\n", b"\n") == blob.replace(b"\r\n", b"\n"), name


def test_repair_retains_accepted_parent_and_slice5_follows_it():
    script = ScriptDirectory.from_config(Config(str(ROOT / "alembic.ini")))
    assert script.get_heads() == ["0033_supported_email_machine_intake"]
    assert script.get_revision("0032_review_runtime_authority").down_revision == "0031_trusted_review_promotion"
    assert script.get_revision("0033_supported_email_machine_intake").down_revision == "0032_review_runtime_authority"
    sources = sorted(p.name for p in (ROOT / "alembic/versions").glob("*.py") if p.name[:4] >= "0032")
    assert sources == ["0032_review_runtime_authority.py", "0033_supported_email_machine_intake.py"]


def test_frozen_downgrade_is_exact_0031_and_all_old_controls_survive_upgrade():
    sql = ROOT / "alembic/versions/sql"
    original = (sql / "0031_trusted_review_promotion.sql").read_text()
    original = "CREATE FUNCTION public.review_runtime()" + original.split("CREATE FUNCTION public.review_runtime()", 1)[1].split("$$;", 1)[0] + "$$;"
    down = (sql / "0032_review_runtime_authority_down.sql").read_text()
    assert down[down.index("CREATE OR REPLACE FUNCTION"):].strip() == original.replace("CREATE FUNCTION", "CREATE OR REPLACE FUNCTION", 1)
    up = (sql / "0032_review_runtime_authority.sql").read_text()
    proxy = " OR EXISTS(SELECT 1 FROM pg_database WHERE datname=current_database() AND pg_get_userbyid(datdba)<>'ap_employee_migration')\n"
    before, after = original.split("AS $$", 1)[1].split(proxy)
    new_body = up.split("AS $$", 1)[1].rstrip()
    assert new_body.startswith(before) and new_body.endswith(after)
    assert proxy not in new_body
    for script in (up, down):
        assert script.count("$$") == 2
        header = "\n".join(line for line in script.split("$$")[0].splitlines()
                           if not line.lstrip().startswith("--")).strip()
        assert header.startswith("CREATE OR REPLACE FUNCTION public.review_runtime() RETURNS void\n")
        assert ";" not in header
        assert script.split("$$")[2].strip() == ";"
        assert script.count("CREATE OR REPLACE FUNCTION public.review_runtime() RETURNS void") == 1
