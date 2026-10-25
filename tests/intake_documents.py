"""Small genuine document fixtures; no financial or customer content."""
from io import BytesIO

from PIL import Image
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, NameObject


def pdf_bytes(width=72):
    writer = PdfWriter()
    page = writer.add_blank_page(width=width, height=72)
    stream = DecodedStreamObject()
    stream.set_data(b"q\nQ\n")
    page[NameObject("/Contents")] = writer._add_object(stream)
    output = BytesIO()
    writer.write(output)
    writer.close()
    return output.getvalue()


def image_bytes(kind, size=(16, 16)):
    output = BytesIO()
    with Image.new("RGB", size, (40, 80, 120)) as image:
        image.save(output, format=kind)
    return output.getvalue()


PDF = pdf_bytes()
PNG = image_bytes("PNG")
JPEG = image_bytes("JPEG")
