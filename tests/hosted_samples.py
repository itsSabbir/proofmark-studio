"""Synthetic, non-sensitive inputs for the opt-in hosted PDF checks."""
from __future__ import annotations

from io import BytesIO

import pypdfium2 as pdfium
from PIL import Image
from pypdf import PdfReader, PdfWriter
from pypdf.generic import (
    ArrayObject, DecodedStreamObject, DictionaryObject, NameObject,
    NumberObject, RectangleObject, TextStringObject,
)

from editor_documents import sample_pdf


def selected_pages(*indices: int) -> bytes:
    reader = PdfReader(BytesIO(sample_pdf()))
    writer = PdfWriter()
    for index in indices:
        writer.add_page(reader.pages[index])
    out = BytesIO()
    writer.write(out)
    return out.getvalue()


def compressible_pdf() -> bytes:
    writer = PdfWriter()
    page = writer.add_page(PdfReader(BytesIO(sample_pdf())).pages[0])
    content = DecodedStreamObject()
    content.set_data(page.get_contents().get_data() + b"\n% compressible test data\n" * 400)
    page[NameObject("/Contents")] = writer._add_object(content)
    out = BytesIO()
    writer.write(out)
    return out.getvalue()


def jpeg(color: str) -> bytes:
    out = BytesIO()
    Image.new("RGB", (40, 30), color).save(out, format="JPEG", quality=95)
    return out.getvalue()


def form_pdf() -> bytes:
    """Build a single text widget with a visible, prefilled appearance."""
    writer = PdfWriter()
    page = writer.add_page(PdfReader(BytesIO(sample_pdf())).pages[0])
    font = writer._add_object(DictionaryObject({
        NameObject("/Type"): NameObject("/Font"),
        NameObject("/Subtype"): NameObject("/Type1"),
        NameObject("/BaseFont"): NameObject("/Helvetica"),
    }))
    resources = DictionaryObject({
        NameObject("/Font"): DictionaryObject({NameObject("/F1"): font}),
    })
    appearance = DecodedStreamObject()
    appearance.set_data(b"q BT /F1 14 Tf 0 g 3 6 Td (Visible Value) Tj ET Q")
    appearance.update({
        NameObject("/Type"): NameObject("/XObject"),
        NameObject("/Subtype"): NameObject("/Form"),
        NameObject("/BBox"): ArrayObject([NumberObject(n) for n in (0, 0, 190, 25)]),
        NameObject("/Resources"): resources,
    })
    widget = writer._add_object(DictionaryObject({
        NameObject("/Type"): NameObject("/Annot"),
        NameObject("/Subtype"): NameObject("/Widget"),
        NameObject("/FT"): NameObject("/Tx"),
        NameObject("/T"): TextStringObject("full_name"),
        NameObject("/V"): TextStringObject("Visible Value"),
        NameObject("/Rect"): RectangleObject((40, 200, 230, 225)),
        NameObject("/F"): NumberObject(4),
        NameObject("/P"): page.indirect_reference,
        NameObject("/DA"): TextStringObject("/F1 14 Tf 0 g"),
        NameObject("/AP"): DictionaryObject({
            NameObject("/N"): writer._add_object(appearance),
        }),
    }))
    page[NameObject("/Annots")] = ArrayObject([widget])
    writer._root_object[NameObject("/AcroForm")] = writer._add_object(DictionaryObject({
        NameObject("/Fields"): ArrayObject([widget]),
        NameObject("/DR"): resources,
        NameObject("/DA"): TextStringObject("/F1 14 Tf 0 g"),
    }))
    out = BytesIO()
    writer.write(out)
    return out.getvalue()


def render_page(data: bytes, index: int = 0) -> Image.Image:
    with pdfium.PdfDocument(data) as document:
        document.init_forms()
        page = document[index]
        bitmap = page.render(scale=1)
        return bitmap.to_pil().convert("RGB").copy()


def dark_pixels(image: Image.Image, box: tuple[int, int, int, int]) -> int:
    region = image.crop(box).convert("L")
    return sum(region.histogram()[:80])


def field_ink(data: bytes) -> int:
    # The widget sits at (40, 200)-(230, 225) on a 540-point page.
    return dark_pixels(render_page(data), (40, 315, 230, 340))

def match_boxes(data: bytes, term: str) -> list[tuple[int, int, int, int]]:
    """Find page text bounds in the coordinates of a 72-DPI page render."""
    with pdfium.PdfDocument(data) as document:
        page = document[0]
        bitmap = page.render(scale=1)
        converter = bitmap.get_posconv(page)
        text = page.get_textpage()
        search = text.search(term, match_case=True)
        boxes = []
        while (match := search.get_next()) is not None:
            for index in range(text.count_rects(*match)):
                left, bottom, right, top = text.get_rect(index)
                points = [converter.to_bitmap(x, y) for x in (left, right) for y in (bottom, top)]
                boxes.append((min(p[0] for p in points), min(p[1] for p in points),
                              max(p[0] for p in points), max(p[1] for p in points)))
        return boxes