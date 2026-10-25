"""Real parser subprocesses, genuine fixtures and bounded invalid inputs."""
from io import BytesIO
from pathlib import Path
import subprocess
import sys
import zlib

import pytest

from app.services.intake import IntakeError, UploadInput, prepare_uploads
from app.storage import structural_validation as validation
from tests.intake_documents import PDF, PNG, JPEG, image_bytes, pdf_bytes
from tests.test_m4_intake import settings


@pytest.mark.parametrize("content,expected", [(PDF,"application/pdf"),(PNG,"image/png"),(JPEG,"image/jpeg")])
def test_genuine_page_and_decodable_frames(content,expected):
    assert validation.validate_structure(BytesIO(content))==expected


@pytest.mark.parametrize("suffix", [b"", b"\n", b"\r\n \t\f\x00", b"\n" * 100])
def test_complete_pdf_terminal_with_ordinary_trailing_whitespace(suffix):
    assert validation.validate_structure(BytesIO(PDF.rstrip(b"\r\n") + suffix)) == "application/pdf"


def test_other_valid_multipage_pdf():
    from pypdf import PdfWriter
    writer = PdfWriter()
    for width in (72, 144, 288):
        writer.add_blank_page(width=width, height=144)
    output = BytesIO()
    writer.write(output)
    writer.close()
    assert validation.validate_structure(output) == "application/pdf"


@pytest.mark.parametrize("content", [
    PDF[:-2], PDF[:-3], PDF[:-5], PDF[:PDF.rindex(b"%%EOF")],
    PDF + b"\ntrailing junk", PDF.replace(b"%%EOF", b"junk\n%%EO"),
    PDF.replace(b"startxref\n323", b"startxref\n0"),
], ids=["partial-eof-2", "reviewer-cut-3", "reviewer-cut-5", "missing-eof",
        "junk-after-eof", "junk-before-partial-eof", "invalid-startxref"])
def test_pdf_terminal_recovery_is_not_structural_validity(content):
    with pytest.raises(validation.StructuralValidationError, match="^INTAKE_UNSUPPORTED_OR_MALFORMED_CONTENT$"):
        validation.validate_structure(BytesIO(content))


@pytest.mark.parametrize("mode,progressive,subsampling", [
    ("RGB", False, 0), ("RGB", False, 1), ("RGB", False, 2),
    ("RGB", True, 0), ("RGB", True, 2), ("L", False, 0), ("L", True, 0),
    ("CMYK", False, 0), ("CMYK", True, 0),
])
def test_genuine_baseline_and_progressive_jpeg(mode, progressive, subsampling):
    from PIL import Image
    # Nonuniform pixels, non-MCU-aligned dimensions and different component/
    # subsampling layouts avoid proving only one encoder's uniform RGB case.
    with Image.new("RGB", (31, 23)) as image:
        image.putdata([(x * 7 % 256, y * 11 % 256, (x + y) * 5 % 256)
                       for y in range(23) for x in range(31)])
        converted = image.convert(mode)
        output = BytesIO()
        converted.save(output, format="JPEG", progressive=progressive, subsampling=subsampling)
        converted.close()
    assert validation.validate_structure(output) == "image/jpeg"


@pytest.mark.parametrize("scan", [b"\x00", b"\xff\x00", b"\x12\x34\x56", b"\x00\x11", None])
def test_reviewed_incomplete_jpeg_entropy_scans_rejected(scan):
    start = JPEG.index(b"\xff\xda")
    start += 2 + int.from_bytes(JPEG[start+2:start+4], "big")
    original = JPEG[start:-2]
    assert original
    replacement = original[:len(original)//2] if scan is None else scan
    damaged = JPEG[:start] + replacement + b"\xff\xd9"
    with pytest.raises(validation.StructuralValidationError, match="^INTAKE_UNSUPPORTED_OR_MALFORMED_CONTENT$"):
        validation.validate_structure(BytesIO(damaged))


def test_parent_permissive_pillow_setting_cannot_affect_child(monkeypatch):
    from PIL import ImageFile
    monkeypatch.setattr(ImageFile, "LOAD_TRUNCATED_IMAGES", True)
    with pytest.raises(validation.StructuralValidationError, match="^INTAKE_UNSUPPORTED_OR_MALFORMED_CONTENT$"):
        validation.validate_structure(BytesIO(no_jpeg_scan_data()))


def no_jpeg_scan_data():
    start=JPEG.index(b"\xff\xda")
    length=int.from_bytes(JPEG[start+2:start+4],"big")
    return JPEG[:start+2+length]+b"\xff\xd9"


def png_without_idat():
    # Genuine IHDR and IEND with correct CRCs, but no pixel stream.
    return PNG[:33]+PNG[-12:]


def broken_png_crc():
    return PNG[:29]+bytes([PNG[29]^1])+PNG[30:]


@pytest.mark.parametrize("content", [
    b"%PDF-1.7\n%%EOF\n", PDF[:-20], PDF.replace(b"xref\n",b"xxxx\n",1),
    PDF.replace(b"/Root",b"/R00t"), PDF.replace(b"/Type /Catalog",b"/Type /Unknown"),
    PDF.replace(b"/Count 1",b"/Count 0"),
    b"\xff\xd8\xff\xd9", b"\xff\xd8\xff\xe0"+b"non-image-content"*2+b"\xff\xd9",
    JPEG[:-2], no_jpeg_scan_data(),
    png_without_idat(), PNG[:-10], broken_png_crc(),
    PNG[:33]+b"\x7f\xff\xff\xffIDAT"+PNG[41:],
    b"not a supported document", image_bytes("GIF"),
], ids=["marker-pdf","truncated-pdf","broken-xref","missing-root","invalid-catalog","empty-page-tree",
        "marker-jpeg","nonimage-jpeg","truncated-jpeg","empty-jpeg-scan","png-no-data","truncated-png",
        "png-crc","png-chunk-length","unsupported-text","unsupported-gif"])
def test_malformed_truncated_and_unsupported_rejected(content):
    with pytest.raises(validation.StructuralValidationError,match="INTAKE_UNSUPPORTED_OR_MALFORMED_CONTENT"):
        validation.validate_structure(BytesIO(content))


@pytest.mark.parametrize("size",[(20_001,1),(5001,5001)])
def test_dimensions_and_decompression_bomb_are_rejected_before_decode(size):
    data=bytearray(PNG)
    data[16:20]=size[0].to_bytes(4,"big")
    data[20:24]=size[1].to_bytes(4,"big")
    data[29:33]=zlib.crc32(data[12:29]).to_bytes(4,"big")
    with pytest.raises(validation.StructuralValidationError):validation.validate_structure(BytesIO(data))


@pytest.mark.parametrize("content,name,claimed",[(PNG,"x.pdf","application/pdf"),(JPEG,"x.png","image/png"),(PDF,"x.pdf","image/jpeg"),(PNG,"x.pdf","image/png")])
def test_actual_structural_type_does_not_trust_mime_or_extension(content,name,claimed):
    with pytest.raises(IntakeError,match="MISMATCH"):
        prepare_uploads([UploadInput(name,claimed,BytesIO(content))],settings())


def test_timeout_has_bounded_error_and_private_temporary_file_is_removed(monkeypatch):
    seen=[]
    def timeout(args,**kwargs):
        path=Path(args[-1]);seen.append(path)
        assert path.exists()
        assert kwargs['timeout']==validation.WALL_SECONDS
        assert kwargs['stdout']==kwargs['stderr']==subprocess.DEVNULL
        assert not any(k.startswith(('TEST_','DATABASE','MIGRATION','WORKER')) for k in kwargs['env'])
        assert kwargs['env']['OPENBLAS_NUM_THREADS'] == kwargs['env']['OMP_NUM_THREADS'] == '1'
        assert args[:3]==[sys.executable,'-I','-B']
        raise subprocess.TimeoutExpired(args,validation.WALL_SECONDS)
    monkeypatch.setattr(validation.subprocess,'run',timeout)
    with pytest.raises(validation.StructuralValidationError,match='^INTAKE_VALIDATION_LIMIT$'):
        validation.validate_structure(BytesIO(PDF))
    assert seen and not seen[0].exists()


def test_resource_guard_is_required_before_parsing(monkeypatch):
    monkeypatch.setattr(validation,'_resource_limits',lambda:(_ for _ in ()).throw(OSError('private detail')))
    monkeypatch.setattr(validation,'_pdf',lambda _:pytest.fail('unbounded parser fallback'))
    assert validation._main()==validation.UNAVAILABLE


def test_pdf_page_budget():
    from pypdf import PdfWriter
    writer=PdfWriter()
    for _ in range(validation.MAX_PAGES+1):writer.add_blank_page(width=72,height=72)
    data=BytesIO();writer.write(data);writer.close()
    with pytest.raises(validation.StructuralValidationError,match="INTAKE_VALIDATION_LIMIT"):
        validation.validate_structure(data)


def test_actual_child_os_memory_limit_is_enforced():
    import os
    code = """
import importlib.util,sys
spec=importlib.util.spec_from_file_location('bounded_validation',sys.argv[1])
module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
module._resource_limits()
try:
    allocation=bytearray(module.MAX_MEMORY*2)
except MemoryError:
    raise SystemExit(0)
raise SystemExit(2)
"""
    env={k:os.environ[k] for k in ('SystemRoot','WINDIR','TEMP','TMP') if k in os.environ}
    result=subprocess.run([sys.executable,'-I','-B','-c',code,str(Path(validation.__file__).resolve())],
        env=env,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,
        timeout=validation.WALL_SECONDS,check=False)
    assert result.returncode==0
