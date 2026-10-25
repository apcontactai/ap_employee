"""Bounded structural parsing only. A valid document is still untrusted.

The child is the current Python interpreter running this fixed script, never a
shell command or a document-selected executable. It receives no DB/provider
credentials, emits no document/exception text, and must install OS resource
limits before importing parsers. This is resource isolation, not malware scanning.
"""
from __future__ import annotations

import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from typing import BinaryIO

MAX_BYTES = 20 * 1024 * 1024
MAX_MEMORY = 256 * 1024 * 1024
WALL_SECONDS = 5
CPU_SECONDS = 4
MAX_PIXELS = 25_000_000
MAX_DIMENSION = 20_000
MAX_PAGES = 200
RESULT_TYPES = {0: "application/pdf", 10: "image/png", 11: "image/jpeg"}
INVALID, UNAVAILABLE, LIMITED = 20, 21, 22


class StructuralValidationError(ValueError):
    pass


def validate_structure(source: BinaryIO) -> str:
    """Stream to a private ephemeral file, parse with hard time/memory bounds."""
    with TemporaryDirectory(prefix="ap-intake-validate-") as directory:
        path = Path(directory) / "source.bin"
        size = 0
        source.seek(0)
        try:
            with path.open("xb") as destination:
                while chunk := source.read(64 * 1024):
                    size += len(chunk)
                    if size > MAX_BYTES:
                        raise StructuralValidationError("INTAKE_SIZE_LIMIT")
                    destination.write(chunk)
            # Do not inherit application secrets, Python paths or user tooling.
            child_env = {k: os.environ[k] for k in ("SystemRoot", "WINDIR", "TEMP", "TMP") if k in os.environ}
            # The strict JPEG binding uses NumPy buffers. Never let its BLAS
            # runtime allocate an arbitrary host-sized thread pool inside the
            # existing memory/CPU envelope. These are fixed values, not inherited.
            child_env.update(OPENBLAS_NUM_THREADS="1", OMP_NUM_THREADS="1")
            try:
                result = subprocess.run(
                    [sys.executable, "-I", "-B", str(Path(__file__).resolve()), str(path)],
                    env=child_env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL, timeout=WALL_SECONDS, check=False,
                )
            except subprocess.TimeoutExpired:
                raise StructuralValidationError("INTAKE_VALIDATION_LIMIT") from None
            except OSError:
                raise StructuralValidationError("INTAKE_VALIDATION_UNAVAILABLE") from None
            if result.returncode in RESULT_TYPES:
                return RESULT_TYPES[result.returncode]
            code = {INVALID: "INTAKE_UNSUPPORTED_OR_MALFORMED_CONTENT", UNAVAILABLE: "INTAKE_VALIDATION_UNAVAILABLE"}.get(
                result.returncode, "INTAKE_VALIDATION_LIMIT")
            raise StructuralValidationError(code)
        finally:
            source.seek(0)


def _resource_limits() -> None:
    if sys.platform == "win32":
        import ctypes
        from ctypes import wintypes

        class BasicLimits(ctypes.Structure):
            _fields_ = [("process_time", ctypes.c_longlong), ("job_time", ctypes.c_longlong),
                ("flags", wintypes.DWORD), ("min_working_set", ctypes.c_size_t), ("max_working_set", ctypes.c_size_t),
                ("active_processes", wintypes.DWORD), ("affinity", ctypes.c_size_t),
                ("priority", wintypes.DWORD), ("scheduling", wintypes.DWORD)]

        class IoCounters(ctypes.Structure):
            _fields_ = [(name, ctypes.c_ulonglong) for name in ("read_ops", "write_ops", "other_ops", "read_bytes", "write_bytes", "other_bytes")]

        class ExtendedLimits(ctypes.Structure):
            _fields_ = [("basic", BasicLimits), ("io", IoCounters), ("process_memory", ctypes.c_size_t),
                ("job_memory", ctypes.c_size_t), ("peak_process_memory", ctypes.c_size_t), ("peak_job_memory", ctypes.c_size_t)]

        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
        kernel.CreateJobObjectW.restype = wintypes.HANDLE
        kernel.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
        kernel.SetInformationJobObject.restype = wintypes.BOOL
        kernel.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
        kernel.AssignProcessToJobObject.restype = wintypes.BOOL
        kernel.GetCurrentProcess.restype = wintypes.HANDLE
        kernel.CloseHandle.argtypes = [wintypes.HANDLE]
        kernel.CloseHandle.restype = wintypes.BOOL
        job = kernel.CreateJobObjectW(None, None)
        if not job:
            raise RuntimeError("Resource limits unavailable")
        limits = ExtendedLimits()
        # PROCESS_TIME | ACTIVE_PROCESS | PROCESS_MEMORY | KILL_ON_JOB_CLOSE.
        limits.basic.flags = 0x2 | 0x8 | 0x100 | 0x2000
        limits.basic.process_time = CPU_SECONDS * 10_000_000
        limits.basic.active_processes = 1
        limits.process_memory = MAX_MEMORY
        if not kernel.SetInformationJobObject(job, 9, ctypes.byref(limits), ctypes.sizeof(limits)) or not kernel.AssignProcessToJobObject(job, kernel.GetCurrentProcess()):
            kernel.CloseHandle(job)
            raise RuntimeError("Resource limits unavailable")
        # Retain the non-inherited handle until process exit. Closing it while
        # still running would terminate the validator before its exit result.
        global _JOB_HANDLE
        _JOB_HANDLE = job
    elif sys.platform.startswith("linux"):
        import resource
        resource.setrlimit(resource.RLIMIT_AS, (MAX_MEMORY, MAX_MEMORY))
        resource.setrlimit(resource.RLIMIT_CPU, (CPU_SECONDS, CPU_SECONDS))
    else:
        # Never fall back to an unbounded parser on an unsupported host.
        raise RuntimeError("Resource limits unavailable")


def _pdf(path: Path) -> int:
    import math
    import re
    from pypdf import PdfReader, apply_configuration
    from pypdf.generic import ContentStream, StreamObject

    # strict=True still recovers a partial %%EOF. Require the actual final
    # trailer, not a recovered marker. PDF whitespace may follow the marker;
    # arbitrary appended bytes are outside this intake contract. Read only the
    # bounded terminal region, then let strict parsing validate the xref/root.
    with path.open("rb") as source:
        size = source.seek(0, 2)
        source.seek(max(0, size - 1024))
        tail = source.read(1024)
    terminal = re.search(rb"(?:^|[\r\n])startxref[\x00\t\n\f\r ]+([0-9]{1,20})[\x00\t\n\f\r ]+%%EOF[\x00\t\n\f\r ]*\Z", tail)
    if terminal is None or not 0 < int(terminal[1]) < size - len(tail) + terminal.start():
        return INVALID
    stream_limit = 8 * 1024 * 1024
    with apply_configuration(
        maximum_declared_stream_length=stream_limit, array_based_stream_maximum_output_length=stream_limit,
        array_maximum_element_count=10_000, dictionary_maximum_element_count=10_000,
        lzw_maximum_output_length=stream_limit, run_length_maximum_output_length=stream_limit,
        zlib_maximum_output_length=stream_limit, brotli_maximum_output_length=stream_limit,
        stream_decoding_work_maximum_length=64 * 1024 * 1024, stream_parsing_work_maximum_count=100_000,
        page_tree_maximum_entries=1000, page_tree_maximum_depth=32, jbig2dec_binary=None,
    ):
        reader = PdfReader(path, strict=True, root_object_recovery_limit=1000)
        if reader.is_encrypted:
            return INVALID
        root = reader.trailer["/Root"]
        if root.get("/Type") != "/Catalog" or root["/Pages"].get("/Type") != "/Pages":
            return INVALID
        count = root["/Pages"]["/Count"]
        if not isinstance(count, int) or not 1 <= count <= MAX_PAGES:
            return LIMITED if isinstance(count, int) and count > MAX_PAGES else INVALID
        if sum(len(group) for group in reader.xref.values()) + len(reader.xref_objStm) > 10_000:
            return LIMITED
        pages = list(reader.pages)
        if len(pages) != count:
            return INVALID
        decoded_total = 0
        for page in pages:
            if page.get("/Type") != "/Page" or page.get("/Parent") is None:
                return INVALID
            box = [float(v) for v in page.mediabox]
            if len(box) != 4 or not all(math.isfinite(v) for v in box):
                return INVALID
            if not (0 < box[2] - box[0] <= MAX_DIMENSION and 0 < box[3] - box[1] <= MAX_DIMENSION):
                return LIMITED
            contents = page.get("/Contents")
            if contents is not None:
                contents = contents.get_object()
                streams = contents if isinstance(contents, list) else [contents]
                if len(streams) > 1000:
                    return LIMITED
                for ref in streams:
                    stream = ref.get_object()
                    if not isinstance(stream, StreamObject):
                        return INVALID
                    decoded_total += len(stream.get_data())
                    if decoded_total > 64 * 1024 * 1024:
                        return LIMITED
                    # Parse content tokens/operators; never render or execute.
                    if len(ContentStream(stream, reader).operations) > 100_000:
                        return LIMITED
    return 0


def _image(path: Path) -> int:
    import warnings
    from PIL import Image, ImageFile, PngImagePlugin

    Image.MAX_IMAGE_PIXELS = MAX_PIXELS
    ImageFile.LOAD_TRUNCATED_IMAGES = False
    PngImagePlugin.MAX_TEXT_CHUNK = 1024 * 1024
    PngImagePlugin.MAX_TEXT_MEMORY = 4 * 1024 * 1024
    with warnings.catch_warnings():
        warnings.simplefilter("error", Image.DecompressionBombWarning)
        with Image.open(path, formats=("PNG", "JPEG")) as image:
            kind = image.format
            if not (0 < image.width <= MAX_DIMENSION and 0 < image.height <= MAX_DIMENSION) or image.width * image.height > MAX_PIXELS:
                return LIMITED
            if getattr(image, "n_frames", 1) != 1:
                return INVALID
            if kind == "JPEG":
                # Pillow/libjpeg suppresses corrupt-data warnings even with
                # LOAD_TRUNCATED_IMAGES=False. Strict TurboJPEG decoding treats
                # recoverable entropy/MCU errors as rejection, including scans
                # that libjpeg otherwise conceals by synthesizing pixels.
                from simplejpeg import decode_jpeg, decode_jpeg_header
                data = path.read_bytes()  # <=20 MiB in the bounded child only.
                height, width, colorspace, _ = decode_jpeg_header(data, strict=True)
                if (width, height) != image.size:
                    return INVALID
                pixels = decode_jpeg(data, colorspace="CMYK" if colorspace in ("CMYK", "YCCK") else "RGB", strict=True)
                if pixels.shape[:2] != (height, width):
                    return INVALID
                del pixels, data
            image.verify()  # PNG chunk/CRC verification; does not decode pixels.
        with Image.open(path, formats=("PNG", "JPEG")) as image:
            if image.format != kind:
                return INVALID
            image.load()  # Mandatory actual frame decode; truncated loads fail.
    return {"PNG": 10, "JPEG": 11}.get(kind, INVALID)


def _main() -> int:
    try:
        _resource_limits()
    except Exception:
        return UNAVAILABLE
    try:
        import logging
        logging.disable(logging.CRITICAL)
        path = Path(sys.argv[1])
        if not 0 < path.stat().st_size <= MAX_BYTES:
            return LIMITED
        with path.open("rb") as source:
            is_pdf = source.read(8).startswith(b"%PDF-")
        return _pdf(path) if is_pdf else _image(path)
    except (ImportError, ModuleNotFoundError):
        return UNAVAILABLE
    except MemoryError:
        return LIMITED
    except Exception:
        return INVALID


if __name__ == "__main__":
    raise SystemExit(_main())
