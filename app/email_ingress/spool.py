"""Generation-object authority for bounded local email scratch.

Linux: flock the directory inode; use its descriptor for data and unlinkat.
Windows: pin directories without delete sharing; delete the exact open handle.
Child lock filenames are never part of this protocol. See operations contract.
"""

from contextlib import contextmanager
import json
import logging
import math
import os
from pathlib import Path
import re
import stat
import sys
import tempfile
import time
from uuid import uuid4

from app.email_ingress.mime_core import MimeFailure

OWNER = "ap-employee-email-spool-v3"
RETENTION_SECONDS = 3600
SLOT_COUNT = 64  # Capacity, not reusable data-path slots.
NAMESPACE_LIMIT = 128
PAYLOADS = {"source", "result.json", *(f"candidate_{n}" for n in range(1, 11))}
GENERATION = re.compile(r"gen-([0-9a-f]{32})")
_maintenance_last = float("-inf")


def _maintenance():
    global _maintenance_last
    now = time.monotonic()
    if now - _maintenance_last >= 60:
        logging.getLogger("ap_employee.ingress").warning("email_spool_maintenance_required")
        _maintenance_last = now


def _plain(path, *, directory=False):
    info = path.lstat()
    return (not stat.S_ISLNK(info.st_mode)
            and not getattr(info, "st_file_attributes", 0) & 0x400
            and (stat.S_ISDIR(info.st_mode) if directory else stat.S_ISREG(info.st_mode)))


def spool_root():
    root = Path(tempfile.gettempdir()) / OWNER
    root.mkdir(mode=0o700, exist_ok=True)
    value = root.lstat()
    if not _plain(root, directory=True) or (os.name == "posix" and (
        value.st_uid != os.getuid() or stat.S_IMODE(value.st_mode) & 0o077
    )):
        raise MimeFailure("PARSER_UNAVAILABLE")
    return root


def _win_api():
    import ctypes
    from ctypes import wintypes

    class Information(ctypes.Structure):
        _fields_ = [("attributes", wintypes.DWORD), ("created", wintypes.FILETIME),
                    ("accessed", wintypes.FILETIME), ("written", wintypes.FILETIME),
                    ("volume", wintypes.DWORD), ("size_high", wintypes.DWORD),
                    ("size_low", wintypes.DWORD), ("links", wintypes.DWORD),
                    ("index_high", wintypes.DWORD), ("index_low", wintypes.DWORD)]

    api = ctypes.WinDLL("kernel32", use_last_error=True)
    api.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD,
                               ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
    api.CreateFileW.restype = wintypes.HANDLE
    api.CloseHandle.argtypes = [wintypes.HANDLE]
    api.CloseHandle.restype = wintypes.BOOL
    api.GetFileInformationByHandle.argtypes = [wintypes.HANDLE, ctypes.POINTER(Information)]
    api.GetFileInformationByHandle.restype = wintypes.BOOL
    api.SetFileInformationByHandle.argtypes = [wintypes.HANDLE, ctypes.c_int,
                                              ctypes.c_void_p, wintypes.DWORD]
    api.SetFileInformationByHandle.restype = wintypes.BOOL
    api.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
    api.CreateMutexW.restype = wintypes.HANDLE
    api.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    api.WaitForSingleObject.restype = wintypes.DWORD
    api.ReleaseMutex.argtypes = [wintypes.HANDLE]
    api.ReleaseMutex.restype = wintypes.BOOL
    return ctypes, api, Information


class Directory:
    """An open generation object, never a replaceable child lock object.

    Data operations are descriptor-relative on Linux. Windows pins its pathname via
    mandatory sharing restrictions, including a pin on the namespace ancestor.
    """
    def __init__(self, path, *, parent=None, exclusive=False, namespace=False, pin=False):
        self.path, self.closed = Path(path), False
        self.fd = None
        self.handle = None
        self.mutex = None
        self.mutex_owned = False
        self.exclusive = exclusive
        try:
            if os.name == "nt":
                self.ctypes, self.api, Info = _win_api()
                # Attribute-only ancestor pins prevent root rename. A kernel
                # mutex keyed by its file ID separately serializes admission.
                access = 0x80 if pin else 0x81
                if exclusive and not namespace:
                    access |= 0x10000  # DELETE
                sharing = 3  # never SHARE_DELETE
                self.handle = self.api.CreateFileW(str(self.path), access, sharing, None,
                                                   3, 0x02000000 | 0x00200000, None)
                if self.handle == self.ctypes.c_void_p(-1).value:
                    self.handle = None
                    raise OSError("EMAIL_SPOOL_BUSY")
                info = Info()
                if not self.api.GetFileInformationByHandle(self.handle, self.ctypes.byref(info)):
                    raise OSError("EMAIL_SPOOL_OWNER")
                if not info.attributes & 0x10 or info.attributes & 0x400:
                    raise OSError("EMAIL_SPOOL_OWNER")
                self.identity = f"{info.volume}:{info.index_high}:{info.index_low}"
                if namespace and exclusive:
                    # Kernel objects cannot be unlinked/replaced by changing a
                    # filesystem child filename. The root's actual file ID keys
                    # admission across Windows sessions; last close destroys it.
                    self.mutex = self.api.CreateMutexW(None, False,
                        "Global\\ap-employee-email-spool-v3-" + self.identity)
                    if not self.mutex:
                        raise OSError("EMAIL_SPOOL_NAMESPACE")
                    result = self.api.WaitForSingleObject(self.mutex, 0)
                    if result not in (0, 0x80):  # acquired / abandoned owner
                        raise OSError("EMAIL_SPOOL_BUSY")
                    self.mutex_owned = True
            elif sys.platform.startswith("linux"):
                import fcntl
                flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
                self.fd = os.open(self.path.name if parent else self.path, flags,
                                  dir_fd=parent.fd if parent else None)
                if not pin:
                    fcntl.flock(self.fd, (fcntl.LOCK_EX if exclusive else fcntl.LOCK_SH) | fcntl.LOCK_NB)
                info = os.fstat(self.fd)
                if info.st_nlink < 2 or (not namespace and info.st_nlink != 2):
                    raise OSError("EMAIL_SPOOL_OWNER")
                self.identity = f"{info.st_dev}:{info.st_ino}"
            else:
                raise OSError("EMAIL_SPOOL_FILESYSTEM_UNSUPPORTED")
        except BaseException:
            self.close()
            raise

    def close(self):
        if self.mutex is not None:
            if self.mutex_owned:
                self.api.ReleaseMutex(self.mutex)
            self.api.CloseHandle(self.mutex)
            self.mutex = None
        if self.fd is not None:
            os.close(self.fd)  # last close releases flock, including on crashes
            self.fd = None
        if self.handle is not None:
            self.api.CloseHandle(self.handle)
            self.handle = None
        self.closed = True

    def __fspath__(self):
        return str(self.path)

    def __str__(self):
        return str(self.path)

    def _check(self):
        if self.closed:
            raise OSError("EMAIL_SPOOL_CAPABILITY_CLOSED")

    def __truediv__(self, name):
        self._check()
        if not isinstance(name, str) or name in ("", ".", "..") or "/" in name or "\\" in name:
            raise OSError("EMAIL_SPOOL_FILENAME")
        return SpoolFile(self, name)

    def exists(self):
        return self.path.exists()

    def is_dir(self):
        return self.path.is_dir()

    def names(self, limit):
        self._check()
        with os.scandir(self.fd if self.fd is not None else self.path) as entries:
            result = []
            for entry in entries:
                if len(result) == limit:
                    raise OSError("EMAIL_SPOOL_CAPACITY")
                result.append(entry.name)
        return result

    def unlink(self, name):
        self._check()
        if self.fd is not None:
            os.unlink(name, dir_fd=self.fd)
        else:
            (self.path / name).unlink()

    def remove_directory(self, namespace):
        if self.fd is not None:
            # Namespace lock excludes all cooperating creation/removal. All
            # payload deletion above was relative to THIS fd, never this name.
            # A valid substituted generation retains its own marker and cannot
            # be removed by rmdir (which refuses nonempty directories).
            os.rmdir(self.path.name, dir_fd=namespace.fd)
        else:
            # No pathname delete/close/reopen window. DELETE access and omitted
            # SHARE_DELETE excluded all parent/parser/cleaner competing handles.
            value = self.ctypes.c_ubyte(1)  # FILE_DISPOSITION_INFO.DeleteFile
            if not self.api.SetFileInformationByHandle(self.handle, 4,
                    self.ctypes.byref(value), self.ctypes.sizeof(value)):
                raise OSError("EMAIL_SPOOL_DELETE")


class _NamedStream:
    """Display name is canonical; the already-open stream is object-bound."""
    def __init__(self, stream, name):
        self.stream, self.name = stream, name

    def __getattr__(self, name):
        return getattr(self.stream, name)

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.stream.close()


class SpoolFile:
    """No saved pathname/fd-number alias can silently adopt a later generation."""
    def __init__(self, directory, name):
        self.directory, self.name = directory, name

    def lstat(self):
        self.directory._check()
        if self.directory.fd is not None:
            return os.stat(self.name, dir_fd=self.directory.fd, follow_symlinks=False)
        return (self.directory.path / self.name).lstat()

    stat = lstat

    def exists(self):
        try:
            self.lstat()
            return True
        except FileNotFoundError:
            return False

    def is_file(self):
        try:
            return stat.S_ISREG(self.lstat().st_mode)
        except FileNotFoundError:
            return False

    def open(self, mode="r", *, encoding=None):
        self.directory._check()
        if mode not in {"r", "rb", "w", "wb"}:
            raise OSError("EMAIL_SPOOL_FILE_MODE")
        flags = os.O_RDONLY if mode.startswith("r") else os.O_WRONLY | os.O_CREAT
        flags |= getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_CLOEXEC", 0) | getattr(os, "O_BINARY", 0)
        name = self.name if self.directory.fd is not None else self.directory.path / self.name
        fd = os.open(name, flags, 0o600, dir_fd=self.directory.fd)
        try:
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                raise OSError("EMAIL_SPOOL_OWNER")
            if mode.startswith("w"):
                os.ftruncate(fd, 0)
            stream = os.fdopen(fd, mode, encoding=encoding if "b" not in mode else None)
        except BaseException:
            os.close(fd)
            raise
        return _NamedStream(stream, str(self.directory.path / self.name))

    def read_bytes(self):
        with self.open("rb") as source:
            return source.read()

    def write_bytes(self, data):
        with self.open("wb") as target:
            return target.write(data)

    def read_text(self, encoding="utf-8"):
        with self.open("r", encoding=encoding) as source:
            return source.read()

    def write_text(self, data, encoding="utf-8"):
        with self.open("w", encoding=encoding) as target:
            return target.write(data)

    def unlink(self):
        self.directory.unlink(self.name)


@contextmanager
def _namespace(*, exclusive=False):
    root = Directory(spool_root(), exclusive=exclusive, namespace=True, pin=not exclusive)
    try:
        yield root
    finally:
        root.close()


@contextmanager
def _generation(root, *, exclusive=False):
    if isinstance(root, Directory):
        root._check()
    path = Path(root)
    if path.parent != spool_root() or not GENERATION.fullmatch(path.name):
        raise OSError("EMAIL_SPOOL_OWNER")
    with _namespace() as base:
        value = Directory(path, parent=base, exclusive=exclusive)
        try:
            if isinstance(root, Directory) and value.identity != root.identity:
                raise OSError("EMAIL_SPOOL_GENERATION_CHANGED")
            yield value
        finally:
            value.close()


def _metadata(root):
    path = root / "owner.json"
    if not _plain(path) or path.stat().st_nlink != 1 or path.stat().st_size > 256:
        raise OSError("EMAIL_SPOOL_OWNER")
    if root.fd is not None:
        fd = os.open("owner.json", os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=root.fd)
        with os.fdopen(fd, "rb") as source:
            info = os.fstat(source.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > 256:
                raise OSError("EMAIL_SPOOL_OWNER")
            raw = source.read(257)
    else:
        raw = path.read_bytes()
    if len(raw) > 256:
        raise OSError("EMAIL_SPOOL_OWNER")
    value = json.loads(raw)
    if (set(value) != {"owner", "created", "nonce"} or value["owner"] != OWNER
            or type(value["created"]) not in (int, float) or not math.isfinite(value["created"])
            or value["created"] < 0 or value["nonce"] != root.path.name[4:]):
        raise OSError("EMAIL_SPOOL_OWNER")
    return value


def generation(root):
    if isinstance(root, Directory) and not root.closed:
        return _metadata(root)["nonce"]
    with _generation(root) as value:
        return _metadata(value)["nonce"]


@contextmanager
def lease(root, *, expected_nonce=None, expected_identity=None):
    with _generation(root) as value:
        marker = _metadata(value)
        if ((expected_nonce is not None and marker["nonce"] != expected_nonce)
                or (expected_identity is not None and value.identity != expected_identity)):
            raise OSError("EMAIL_SPOOL_GENERATION_CHANGED")
        yield value


def _remove(root, *, now, expired_only, expected_nonce=None, expected_identity=None):
    if not expired_only and expected_nonce is None:
        raise OSError("EMAIL_SPOOL_GENERATION_REQUIRED")
    with _generation(root, exclusive=True) as value:
        marker = _metadata(value)
        if ((expected_nonce is not None and marker["nonce"] != expected_nonce)
                or (expected_identity is not None and value.identity != expected_identity)):
            raise OSError("EMAIL_SPOOL_GENERATION_CHANGED")
        if expired_only and now - marker["created"] < RETENTION_SECONDS:
            return False
        with _namespace(exclusive=True) as namespace:
            # Validation rejects ambiguity; authority for every unlink is the
            # already-open generation object, not this one-time name check.
            info, opened = value.path.lstat(), (os.fstat(value.fd) if value.fd is not None else None)
            if not _plain(value.path, directory=True) or (opened is not None and
                    (info.st_dev, info.st_ino) != (opened.st_dev, opened.st_ino)):
                raise OSError("EMAIL_SPOOL_GENERATION_CHANGED")
            names = value.names(len(PAYLOADS) + 1)
            if any(n not in PAYLOADS | {"owner.json"} or not _plain(value / n)
                   or (value / n).stat().st_nlink != 1 for n in names):
                raise OSError("EMAIL_SPOOL_OWNER")
            for name in names:
                if name in PAYLOADS:
                    value.unlink(name)
            value.unlink("owner.json")
            value.remove_directory(namespace)
    return True


def _inventory(namespace):
    names = namespace.names(NAMESPACE_LIMIT)
    generations = [n for n in names if GENERATION.fullmatch(n)]
    if len(generations) != len(names):
        _maintenance()
    return generations


def cleanup_spools():
    try:
        with _namespace() as base:
            names = _inventory(base)
    except OSError:
        _maintenance()
        return 0
    removed = 0
    for name in names:
        try:
            removed += _remove(spool_root() / name, now=time.time(), expired_only=True)
        except FileNotFoundError:
            if (spool_root() / name).exists():
                _maintenance()  # incomplete marker, not a concurrent reclamation
            continue
        except OSError as error:
            # Busy active work is routine. Ambiguous/unknown objects require
            # private maintenance; diagnostics contain static codes only.
            if str(error) != "EMAIL_SPOOL_BUSY" and getattr(error, "errno", None) != 11:
                _maintenance()
        except (ValueError, TypeError):
            _maintenance()
    return removed


@contextmanager
def owned_spool():
    cleanup_spools()
    nonce = uuid4().hex
    path = spool_root() / ("gen-" + nonce)
    try:
        with _namespace(exclusive=True) as base:
            if len(_inventory(base)) >= SLOT_COUNT:
                raise OSError("EMAIL_SPOOL_CAPACITY")
            # No reusable slot data pathname. mkdir is exclusive; no retry at an
            # existing name, and stale parent/parser capabilities carry inode ID.
            if base.fd is not None:
                os.mkdir(path.name, mode=0o700, dir_fd=base.fd)
            else:
                path.mkdir(mode=0o700)
            created = Directory(path, parent=base, exclusive=True)
            try:
                (created / "owner.json").write_text(json.dumps(
                    {"owner": OWNER, "created": time.time(), "nonce": nonce}), encoding="ascii")
                identity = created.identity
            finally:
                created.close()
    except OSError:
        _maintenance()
        raise MimeFailure("PARSER_UNAVAILABLE") from None
    try:
        with lease(path, expected_nonce=nonce, expected_identity=identity) as value:
            yield value
    finally:
        try:
            _remove(path, now=time.time(), expired_only=False,
                    expected_nonce=nonce, expected_identity=identity)
        except (OSError, ValueError, TypeError):
            logging.getLogger("ap_employee.ingress").warning("email_spool_cleanup_deferred")
