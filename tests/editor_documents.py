"""Small, deterministic in-memory PDFs for the editor's browser tests."""
import io

from PIL import Image, ImageDraw
from pypdf import PdfWriter
from pypdf.generic import ArrayObject, DecodedStreamObject, DictionaryObject, NameObject


def sample_pdf(*, locked: bool = False, rotated: bool = False) -> bytes:
    writer = PdfWriter()
    face = DictionaryObject({
        NameObject("/Type"): NameObject("/Font"),
        NameObject("/Subtype"): NameObject("/Type1"),
        NameObject("/BaseFont"): NameObject("/Helvetica"),
    })
    font = writer._add_object(face)
    for label in ("Original line", "Keep this line", ""):
        page = writer.add_blank_page(width=420, height=540)
        if rotated:
            page.rotate(90)
        if not label:
            continue
        page[NameObject("/Resources")] = DictionaryObject({
            NameObject("/Font"): DictionaryObject({NameObject("/F1"): font})
        })
        content = DecodedStreamObject()
        content.set_data(
            b"0.8 0.9 1 rg 25 375 340 75 re f 0 g\n"
            + f"BT /F1 14 Tf 40 410 Td ({label}) Tj ET\n".encode()
            + b"BT /F1 10 Tf 40 60 Td (Footer) Tj ET\n"
        )
        page[NameObject("/Contents")] = writer._add_object(content)
    if locked:
        writer.encrypt("test-password")
    stream = io.BytesIO()
    writer.write(stream)
    return stream.getvalue()


def layered_pdf(*, shared_art: bool = False) -> bytes:
    writer = PdfWriter(clone_from=io.BytesIO(sample_pdf()))
    page = writer.pages[0]
    words = DecodedStreamObject()
    art = b"30 80 50 15 re f " if shared_art else b""
    words.set_data(
        b"/P << /MCID 3 >> BDC BT /F1 14 Tf 40 410 Td (Tagged line) Tj ET "
        + art + b"EMC\n"
        b"q 40 100 20 20 re W n BT /F1 14 Tf 40 105 Td (Clipped line) Tj ET Q\n"
    )
    overlay = DecodedStreamObject()
    overlay.set_data(b"1 0 0 rg 60 400 55 30 re f\n")
    page[NameObject("/Contents")] = ArrayObject([
        writer._add_object(words), writer._add_object(overlay),
    ])
    stream = io.BytesIO()
    writer.write(stream)
    return stream.getvalue()


def scanned_pdf() -> bytes:
    image = Image.new("RGB", (470, 600), "white")
    draw = ImageDraw.Draw(image)
    draw.text((32, 42), "Scanned application", fill="black")
    draw.line((32, 120, 425, 120), fill="black")
    stream = io.BytesIO()
    image.save(stream, format="PDF", resolution=72)
    return stream.getvalue()
