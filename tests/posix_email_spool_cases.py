"""Deterministic real Linux filesystem/flock interleavings, no DB/provider.

Run on supported POSIX: python -B -m unittest tests.posix_email_spool_cases -v.
Only scheduling barriers are injected; lock/IO/allocation results are real.
"""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest

from app.email_ingress import spool


def implementation():
    # Red proof can load the frozen blocked source in RAM, never edit product.
    source = os.environ.get("SPOOL_TEST_SOURCE")
    if source:
        exec(compile(Path(source).read_bytes(), source, "exec"), spool.__dict__)
    return spool


spool = implementation()
ROOT = Path(__file__).resolve().parents[1]
BOOT = "from tests.posix_email_spool_cases import spool\n"


class PosixSpoolCases(unittest.TestCase):
    def setUp(self):
        self.assertEqual(os.name, "posix", "run this suite on real Linux")
        self.directory = tempfile.TemporaryDirectory(prefix="ap-spool-structural-")
        self.previous = tempfile.tempdir
        tempfile.tempdir = self.directory.name
        self.environment = {"PATH": "/usr/bin:/bin", "LANG": "C.UTF-8", "TMPDIR": self.directory.name,
                            "PYTHONPATH": str(ROOT), "PYTHONDONTWRITEBYTECODE": "1"}
        if os.environ.get("SPOOL_TEST_SOURCE"):
            self.environment["SPOOL_TEST_SOURCE"] = os.environ["SPOOL_TEST_SOURCE"]

    def tearDown(self):
        tempfile.tempdir = self.previous
        self.directory.cleanup()

    def spawn(self, code, *args):
        p = subprocess.Popen([sys.executable, "-B", "-c", BOOT + code, *map(str, args)],
            cwd=ROOT, env=self.environment, stdin=subprocess.PIPE,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.addCleanup(self.stop, p)
        return p

    @staticmethod
    def stop(p):
        if p.poll() is None:
            p.kill()
        p.communicate(timeout=10)

    def finish(self, p, data=b"x", code=0):
        out, err = p.communicate(data, timeout=15)
        self.assertEqual(p.returncode, code, err.decode(errors="replace"))
        self.assertEqual(out, b"")
        # Only controlled cleanup codes, never private content/paths.
        self.assertTrue(all(line in (b"email_spool_cleanup_deferred", b"email_spool_maintenance_required")
                            for line in err.splitlines()), err)

    @staticmethod
    def expired(root):
        p = Path(root) / "owner.json"
        marker = json.loads(p.read_text())
        marker["created"] = time.time() - 3601
        p.write_text(json.dumps(marker))

    def orphan(self):
        p = self.spawn("""
import os,json
with spool.owned_spool() as root:
 for name in ('source','candidate_1','result.json'):(root/name).write_bytes(b'synthetic '+name.encode())
 print(str(root),flush=True)
 os._exit(73)
""")
        root = Path(p.stdout.readline().decode().strip())
        self.finish(p, b"", code=73)
        return root

    def inspected_cleaner(self, root=None):
        p = self.spawn("""
import json,sys,time
original=spool._metadata
armed=False
paused=False
def barrier(root):
 global paused
 value=original(root)
 if armed and not paused:
  paused=True
  print(json.dumps({'path':str(root),'nonce':value['nonce']}),flush=True)
  assert sys.stdin.read(1)=='x'
 return value
spool._metadata=barrier
with spool.owned_spool() as root:
 for name in ('source','candidate_1','result.json'):(root/name).write_bytes(b'generation A '+name.encode())
 marker=root/'owner.json';v=json.loads(marker.read_text());v['created']=time.time()-3601;marker.write_text(json.dumps(v))
 armed=True
""")
        v = json.loads(p.stdout.readline())
        return p, Path(v["path"])

    def snapshot(self, root):
        root = Path(root)
        return (root.stat().st_dev, root.stat().st_ino,
                {n: (root/n).read_bytes() for n in ('source','candidate_1','result.json','owner.json')})

    def test_latest_reviewer_post_validation_lock_replacement(self):
        p, a = self.inspected_cleaner()
        # EXACT external mutation: only unlink/recreate the old sibling lock.
        old = spool.spool_root()/'lease-00'
        old.touch(exist_ok=True)
        opened = os.open(old, os.O_RDONLY)
        try:
            identity = os.fstat(opened).st_ino
            old.unlink();old.touch(mode=0o600)
            self.assertNotEqual(identity, old.stat().st_ino)
            reclaimed = spool.cleanup_spools()
            # The blocked v2 actually reclaims A. V3 cannot reclaim an inode
            # whose directory flock is held; B can still be admitted separately.
            self.assertIn(reclaimed, (0, 1))
            with spool.owned_spool() as live:
                b = Path(live)
                for n in ('source','candidate_1','result.json'):(live/n).write_bytes(b'generation B '+n.encode())
                before = self.snapshot(b)
                self.finish(p)
                self.assertTrue(b.is_dir(), 'stale cleaner deleted B directory')
                self.assertEqual(self.snapshot(b), before)
                if spool.OWNER.endswith('v3'):
                    self.assertEqual(reclaimed, 0)
                    self.assertNotEqual(a, b)
        finally:
            os.close(opened)

    def stale_open_cleaner(self, root):
        p = self.spawn("""
import fcntl,sys,time
from pathlib import Path
original=fcntl.flock
paused=False
def barrier(fd,mode):
 global paused
 if mode & fcntl.LOCK_EX and not paused:
  paused=True;print('OPENED',flush=True);assert sys.stdin.read(1)=='x'
 return original(fd,mode)
fcntl.flock=barrier
try:spool._remove(Path(sys.argv[1]),now=time.time(),expired_only=True)
except OSError:pass
""", root)
        self.assertEqual(p.stdout.readline(), b"OPENED\n")
        return p

    def test_old_open_descriptor_active_replacement(self):
        a=self.orphan();self.expired(a)
        p=self.stale_open_cleaner(a)
        self.assertEqual(spool.cleanup_spools(),1)
        with spool.owned_spool() as live:
            for n in ('source','candidate_1','result.json'):(live/n).write_bytes(b'B '+n.encode())
            b=Path(live);before=self.snapshot(b)
            self.finish(p)
            self.assertEqual(self.snapshot(b),before)
            self.assertNotEqual(a,b)

    def test_old_open_descriptor_idle_new_generation(self):
        a=self.orphan();self.expired(a);p=self.stale_open_cleaner(a)
        self.assertEqual(spool.cleanup_spools(),1)
        b=self.orphan();before=self.snapshot(b)
        self.finish(p)
        self.assertEqual(self.snapshot(b),before)
        self.assertEqual(spool.cleanup_spools(),0)

    def test_parent_death_live_parser_and_delayed_parser(self):
        parent=self.spawn("""
import json,os,sys,time
from email.message import EmailMessage
m=EmailMessage();m['From']='synthetic@example.test';m['To']='ap@example.test';m.set_content('Synthetic only')
m.add_attachment(b'%PDF-1.7 synthetic fixture',maintype='application',subtype='pdf',filename='safe.pdf')
with spool.owned_spool() as root:
 (root/'source').write_bytes(m.as_bytes())
 p=root/'owner.json';v=json.loads(p.read_text());v['created']-=3601;p.write_text(json.dumps(v))
 print(json.dumps({'path':str(root),'nonce':spool.generation(root),'identity':root.identity}),flush=True)
 assert sys.stdin.read(1)=='x'
 os._exit(73)
""")
        v=json.loads(parent.stdout.readline());a=Path(v['path'])
        parser=self.spawn("""
import sys
from app.email_ingress import mime_runner
original=mime_runner.parse_owned
def scheduled(pinned):
 print('PARSER',flush=True);assert sys.stdin.read(1)=='x'
 original(pinned)  # actual bounded repository MIME parser, not a parser fake
mime_runner.parse_owned=scheduled
mime_runner.main()
""",a,v['nonce'],v['identity'])
        self.assertEqual(parser.stdout.readline(),b'PARSER\n')
        self.assertEqual(spool.cleanup_spools(),0)
        self.finish(parent,code=73)
        self.assertEqual(spool.cleanup_spools(),0)
        with spool.owned_spool() as live:
            for n in ('source','candidate_1','result.json'):(live/n).write_bytes(b'B '+n.encode())
            b=Path(live);before=self.snapshot(b)
            self.finish(parser)  # delayed A parser runs while B actively exists
            self.assertEqual((a/'candidate_1').read_bytes(),b'%PDF-1.7 synthetic fixture')
            self.assertTrue(json.loads((a/'result.json').read_text())['parts'])
            self.assertEqual(self.snapshot(b),before)
            self.assertEqual(spool.cleanup_spools(),1)
            delayed=self.spawn("""
import sys
from pathlib import Path
try:
 with spool.lease(Path(sys.argv[1]),expected_nonce=sys.argv[2],expected_identity=sys.argv[3]) as old:
  (old/'source').read_bytes();(old/'result.json').write_bytes(b'BAD')
  raise AssertionError('stale parser adopted another object')
except OSError:pass
""",a,v['nonce'],v['identity'])
            self.finish(delayed,b'')
            with self.assertRaises(OSError):
                with spool.lease(b,expected_nonce=v['nonce'],expected_identity=v['identity']):
                    self.fail('old token adopted B')
            self.assertEqual(self.snapshot(b),before)

    def test_two_cleaners_one_reclamation(self):
        root=self.orphan();self.expired(root)
        processes=[self.spawn("""
import sys
print('READY',flush=True);assert sys.stdin.read(1)=='x'
print(spool.cleanup_spools(),flush=True)
""") for _ in range(2)]
        for p in processes:self.assertEqual(p.stdout.readline(),b'READY\n')
        for p in processes:p.stdin.write(b'x');p.stdin.flush()
        total=0
        for p in processes:
            out,err=p.communicate(timeout=10)
            self.assertEqual(p.returncode,0);self.assertEqual(err,b'');total+=int(out)
        self.assertEqual(total,1);self.assertFalse(root.exists())

    def test_renamed_generation_and_recreated_path_fail_closed(self):
        root=self.orphan();self.expired(root);p=self.stale_open_cleaner(root)
        moved=root.with_name('operator-moved')
        root.rename(moved)
        root.mkdir();(root/'owner.json').write_bytes(b'not repository metadata')
        (root/'source').write_bytes(b'foreign replacement')
        self.finish(p)
        self.assertTrue((moved/'source').exists())
        self.assertEqual((root/'source').read_bytes(),b'foreign replacement')

    def test_pinned_data_io_survives_directory_rename_without_redirect(self):
        with spool.owned_spool() as active:
            a=Path(active);(active/'source').write_bytes(b'A')
            moved=a.with_name('operator-moved')
            a.rename(moved);a.mkdir();(a/'source').write_bytes(b'B')
            self.assertEqual((active/'source').read_bytes(),b'A')
            (active/'result.json').write_bytes(b'A output')
            self.assertFalse((a/'result.json').exists())
        self.assertEqual((a/'source').read_bytes(),b'B')
        self.assertTrue((moved/'source').exists())  # ambiguous cleanup refused

    def test_metadata_replacement_hardlink_and_bad_link_count(self):
        for mode in ('metadata','hardlink','directory_link_count','symlink'):
            with self.subTest(mode=mode):
                a=self.orphan();self.expired(a)
                if mode=='metadata':
                    (a/'owner.json').unlink();(a/'owner.json').write_text('{"owner":"foreign"}')
                elif mode=='hardlink':os.link(a/'source',a.parent/'external-link')
                elif mode=='directory_link_count':(a/'unknown-child').mkdir()
                else:
                    (a/'source').unlink();(a/'source').symlink_to('/does-not-exist')
                self.assertEqual(spool.cleanup_spools(),0)
                self.assertTrue(a.exists())

    def test_lock_rename_unlink_never_changes_active_authority(self):
        with spool.owned_spool() as live:
            a=Path(live);(live/'source').write_bytes(b'active')
            self.expired(a)
            old=spool.spool_root()/'lease-00';old.touch()
            old.rename(old.with_name('renamed-lock'));old.touch();old.unlink();old.touch()
            self.assertEqual(spool.cleanup_spools(),0)
            self.assertEqual((live/'source').read_bytes(),b'active')

    def test_recent_expiry_malformed_and_bounded_capacity(self):
        a=self.orphan()
        self.assertEqual(spool.cleanup_spools(),0)
        original=(a/'owner.json').read_text()
        for bad in ('{','null','{"created":NaN}'):
            (a/'owner.json').write_text(bad)
            self.assertEqual(spool.cleanup_spools(),0);self.assertTrue((a/'source').exists())
        (a/'owner.json').write_text(original);self.expired(a)
        self.assertEqual(spool.cleanup_spools(),1);self.assertEqual(spool.cleanup_spools(),0)
        spool.SLOT_COUNT=2
        try:
            a=self.orphan();b=self.orphan()
            with self.assertRaises(spool.MimeFailure):
                with spool.owned_spool():self.fail('capacity exceeded')
            self.assertEqual(len(list(spool.spool_root().glob('gen-*'))),2)
        finally:spool.SLOT_COUNT=64

    def test_closed_file_capability_refuses_real_fd_number_reuse(self):
        with spool.owned_spool() as a:
            old_number=a.fd
            saved=a/'source';saved.write_bytes(b'A')
        with spool.owned_spool() as b:
            self.assertEqual(b.fd,old_number)  # actual kernel fd-number reuse
            (b/'source').write_bytes(b'B')
            for operation in (saved.read_bytes,lambda:saved.write_bytes(b'BAD')):
                with self.assertRaisesRegex(OSError,'CAPABILITY_CLOSED'):operation()
            self.assertEqual((b/'source').read_bytes(),b'B')

    def test_namespace_substitution_after_final_check_cannot_redirect_unlinkat(self):
        with spool.owned_spool() as b:
            for n in ('source','candidate_1','result.json'):(b/n).write_bytes(b'B '+n.encode())
            old_b=Path(b)
            cleaner=self.spawn("""
import sys,time,json
original=spool.Directory.unlink
paused=False
def scheduled(directory,name):
 global paused
 if not paused:
  paused=True;print(str(directory),flush=True);assert sys.stdin.read(1)=='x'
 return original(directory,name)  # actual fd-relative unlink, no fake result
spool.Directory.unlink=scheduled
with spool.owned_spool() as a:
 for n in ('source','candidate_1','result.json'):(a/n).write_bytes(b'A '+n.encode())
""")
            a=Path(cleaner.stdout.readline().decode().strip())
            # Cleaner passed ALL checks and holds its real directory+namespace
            # locks. External namespace changes ignore advisory POSIX locks.
            a.rename(a.with_name('operator-moved-A'))
            old_b.rename(a)
            before=self.snapshot(a)
            self.finish(cleaner)
            self.assertEqual(self.snapshot(a),before)
            self.assertEqual((b/'source').read_bytes(),b'B source')


if __name__=='__main__':unittest.main()
