"""Real OS crash/lease/restart checks; synthetic content, no database authority."""

from io import BytesIO
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

import pytest

from app.email_ingress import spool
from app.email_ingress.mime import parse_message
from tests.test_m4_intake_channels import config, message, PDF


@pytest.fixture
def private_temp(tmp_path, monkeypatch):
    monkeypatch.setattr(spool, "_maintenance_last", float("-inf"))
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    monkeypatch.setenv("TEMP", str(tmp_path))
    monkeypatch.setenv("TMP", str(tmp_path))
    return tmp_path


def child(code):
    result = subprocess.run(
        [sys.executable, "-B", "-c", code], capture_output=True, timeout=25
    )
    assert not result.stdout and not result.stderr
    return result


def stale(root):
    p = root / "owner.json"
    value = json.loads(p.read_text())
    value["created"] = time.time() - spool.RETENTION_SECONDS - 1
    p.write_text(json.dumps(value))


def crash_after_parse():
    result = child("""
import os
from io import BytesIO
from app.email_ingress.mime import parse_message
from tests.test_m4_intake_channels import config,message,PDF
with parse_message(BytesIO(message([('synthetic.pdf','application/pdf',PDF)])),config()):
 os._exit(73)
""")
    assert result.returncode == 73
    roots = list(spool.spool_root().glob("gen-*"))
    assert len(roots) == 1
    return roots[0]


def test_normal_and_exception_cleanup_immediate(private_temp):
    for fail in (False, True):
        try:
            with parse_message(BytesIO(message([("safe.pdf", "application/pdf", PDF)])), config()) as (_, inputs):
                root = Path(inputs[0].source.name).parent
                assert root.exists()
                if fail:
                    raise RuntimeError("synthetic failure")
        except RuntimeError:
            assert fail
        assert not root.exists()


def test_hard_exit_recent_stale_restart_idempotency_and_no_logging(private_temp, caplog):
    root = crash_after_parse()
    assert root.is_dir() and (root / "source").is_file()
    assert (root / "candidate_1").read_bytes() == PDF
    assert spool.cleanup_spools() == 0  # recent orphan is retained for one hour
    assert root.exists()
    stale(root)
    assert child("from app.email_ingress.spool import cleanup_spools; assert cleanup_spools()==1").returncode == 0
    assert not root.exists()
    assert spool.cleanup_spools() == 0
    assert not caplog.records


def test_old_active_lease_is_not_deleted_across_processes(private_temp):
    with spool.owned_spool() as root:
        (root / "source").write_bytes(b"private synthetic context")
        stale(root)
        assert child("from app.email_ingress.spool import cleanup_spools; assert cleanup_spools()==0").returncode == 0
        assert (root / "source").exists()
    assert not root.exists()


def test_unrelated_unmarked_and_unexpected_entries_untouched(private_temp, caplog):
    unrelated = private_temp / "ap-email-unrelated"
    unrelated.mkdir()
    (unrelated / "source").write_bytes(b"unrelated")
    unknown = spool.spool_root() / ("gen-" + "0" * 32)
    unknown.mkdir()
    (unknown / "source").write_bytes(b"not owned")
    with spool.owned_spool() as owned:
        owned_path = Path(owned)
        stale(owned)
        (owned / "unexpected").write_bytes(b"do not remove")
    assert owned.exists()  # unknown content fails closed even on normal cleanup
    assert spool.cleanup_spools() == 0
    assert (owned_path / "unexpected").read_bytes() == b"do not remove"
    assert (unknown / "source").read_bytes() == b"not owned"
    assert (unrelated / "source").read_bytes() == b"unrelated"
    assert sorted(r.getMessage() for r in caplog.records) == [
        "email_spool_cleanup_deferred", "email_spool_maintenance_required"
    ]


def test_filesystem_failure_logs_only_fixed_code(private_temp, caplog, monkeypatch):
    original = Path.unlink
    def denied(path, *args, **kwargs):
        if path.name == "source":
            raise OSError("private MIME/context/path must not escape")
        return original(path, *args, **kwargs)
    with monkeypatch.context() as patch:
        patch.setattr(Path, "unlink", denied)
        with spool.owned_spool() as root:
            root_path = Path(root)
            (root / "source").write_bytes(b"private synthetic raw MIME")
    assert (root_path / "source").exists()  # deferred safely, never a fabricated completion
    assert [(r.levelname, r.getMessage()) for r in caplog.records] == [
        ("WARNING", "email_spool_cleanup_deferred")
    ]


def test_fixed_capacity_and_bounded_namespace_enumeration(private_temp, monkeypatch):
    from contextlib import contextmanager
    base = spool.spool_root()
    for n in range(spool.SLOT_COUNT):
        (base / ("gen-" + f"{n:032x}")).mkdir()
    for n in range(100):
        (base / f"unrelated-{n}").mkdir()
    original = os.scandir
    counts = []
    @contextmanager
    def bounded(*args):
        with original(*args) as entries:
            counts.append(0)
            position = len(counts) - 1
            def counted():
                for entry in entries:
                    counts[position] += 1
                    assert counts[position] <= spool.NAMESPACE_LIMIT + 1
                    yield entry
            yield counted()
    monkeypatch.setattr(os, "scandir", bounded)
    assert spool.cleanup_spools() == 0
    with pytest.raises(ValueError, match="PARSER_UNAVAILABLE"):
        with spool.owned_spool():
            pass
    assert counts and all(n <= spool.NAMESPACE_LIMIT + 1 for n in counts)


def test_parser_child_lease_also_protects_spool(private_temp):
    # A child holding a shared lease still protects files after the allocating
    # parent's lease closes (the OS automatically closes it on a hard exit).
    root = crash_after_parse()
    stale(root)
    proc = subprocess.Popen([sys.executable, "-B", "-c", """
import sys
from pathlib import Path
from app.email_ingress.spool import lease
with lease(Path(sys.argv[1])):
 print('READY',flush=True)
 sys.stdin.read(1)
""", str(root)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    try:
        assert proc.stdout.readline() == (b"READY\r\n" if os.name == "nt" else b"READY\n")
        assert spool.cleanup_spools() == 0
        assert (root / "source").exists()
    finally:
        _, stderr = proc.communicate(b"x", timeout=10)
        assert proc.returncode == 0 and not stderr
    assert spool.cleanup_spools() == 1


def test_idle_worker_sweeps_without_fabricating_completion(private_temp):
    from app.email_worker import EmailWorker

    root = crash_after_parse()
    stale(root)
    worker = object.__new__(EmailWorker)
    calls = []
    def phase(sql):
        calls.append(sql)
        return None
    worker.phase = phase
    assert worker.run_once() == "IDLE"
    assert not root.exists()
    assert calls == ["SELECT ap_execution.email_recover()", "SELECT ap_execution.email_claim()"]


def test_generation_names_and_stale_parser_identity(private_temp):
    root = crash_after_parse()
    nonce = spool.generation(root)
    with spool.lease(root) as old:
        identity = old.identity
    stale(root)
    assert spool.cleanup_spools() == 1
    with spool.owned_spool() as active:
        assert Path(active) != root
        (active / "source").write_bytes(b"new synthetic source")
        with pytest.raises(OSError, match="GENERATION_CHANGED"):
            with spool.lease(Path(active), expected_nonce=nonce, expected_identity=identity):
                raise AssertionError("stale parser adopted replacement")
        assert (active / "source").read_bytes() == b"new synthetic source"


def test_directory_sharing_or_pinned_descriptor_not_child_lock(private_temp):
    with spool.owned_spool() as active:
        root = Path(active)
        (active / "source").write_bytes(b"active synthetic content")
        stale(root)
        lock = spool.spool_root() / "lease-00"
        lock.touch(); lock.unlink(); lock.touch()
        assert spool.cleanup_spools() == 0
        assert (active / "source").read_bytes() == b"active synthetic content"
        if os.name == "nt":
            with pytest.raises(OSError):
                root.rename(root.with_name("operator-replaced"))


def test_namespace_admission_is_real_cross_process_exclusion(private_temp):
    # Real root-directory flock (Linux) or root-file-ID kernel mutex (Windows).
    with spool._namespace(exclusive=True):
        result = subprocess.run([sys.executable, "-B", "-c", """
from app.email_ingress import spool
try:
 with spool.owned_spool():raise AssertionError('namespace exclusion bypassed')
except spool.MimeFailure as error:assert str(error)=='PARSER_UNAVAILABLE'
"""], capture_output=True, timeout=15)
        assert result.returncode == 0 and not result.stdout
        assert all(line == b"email_spool_maintenance_required" for line in result.stderr.splitlines())


def test_closed_directory_and_saved_file_capability_cannot_adopt_reused_fd(private_temp):
    with spool.owned_spool() as a:
        stale_file = a / "source"
        stale_file.write_bytes(b"A")
    with spool.owned_spool() as b:
        (b / "source").write_bytes(b"B")
        with pytest.raises(OSError, match="CAPABILITY_CLOSED"):
            stale_file.read_bytes()
        with pytest.raises(OSError, match="CAPABILITY_CLOSED"):
            stale_file.write_bytes(b"BAD")
        with pytest.raises(OSError, match="CAPABILITY_CLOSED"):
            with spool.lease(a):
                raise AssertionError("closed generation adopted new work")
        assert (b / "source").read_bytes() == b"B"
