"""Opt-in, synthetic hosted checks; set PROOFMARK_TEST_ORIGIN to an HTTPS origin.

Requires pytest, httpx, Pillow, pypdf, and pypdfium2 in the test environment.
"""
from __future__ import annotations

import json
import os
from io import BytesIO
from typing import Iterator
from urllib.parse import urlsplit
from zipfile import ZipFile

import pytest

ORIGIN = os.environ.get("PROOFMARK_TEST_ORIGIN", "").strip()
if not ORIGIN:
    pytest.skip("Set PROOFMARK_TEST_ORIGIN to run hosted PDF checks", allow_module_level=True)

try:
    parsed = urlsplit(ORIGIN)
    parsed.port  # Force invalid ports to fail before any requests.
    valid_origin = (
        parsed.scheme == "https" and bool(parsed.hostname)
        and parsed.username is None and parsed.password is None
        and parsed.path in ("", "/") and not parsed.query and not parsed.fragment
    )
except ValueError as exc:
    raise pytest.UsageError("PROOFMARK_TEST_ORIGIN must be an HTTPS origin") from exc
if not valid_origin:
    raise pytest.UsageError("PROOFMARK_TEST_ORIGIN must be an HTTPS origin without a path")

import httpx
from PIL import Image, ImageChops, ImageStat
from pypdf import PdfReader

from editor_documents import sample_pdf
from hosted_samples import (
    compressible_pdf, dark_pixels, field_ink, form_pdf, jpeg, match_boxes, render_page, selected_pages,
)


ENDPOINTS = (
    "merge", "split", "organize-pdf", "compress-pdf", "rotate-pdf",
    "delete-pdf-pages", "pdf-to-jpg", "pdf-to-png", "pdf-to-text",
    "pdf-to-markdown", "pdf-to-html", "jpg-to-pdf", "number-pages",
    "crop-pdf", "redact-pdf", "watermark-pdf", "pdf-form-filler",
    "sign-pdf", "unlock-pdf", "protect-pdf", "flatten-pdf",
)


@pytest.fixture(scope="module")
def client() -> Iterator[httpx.Client]:
    with httpx.Client(base_url=ORIGIN, timeout=90.0, follow_redirects=False) as session:
        yield session


def _post(client: httpx.Client, endpoint: str, pdf: bytes, **fields: str) -> httpx.Response:
    return client.post(
        f"/api/{endpoint}", files={"file": ("sample.pdf", pdf, "application/pdf")},
        data=fields,
    )


def _ok(response: httpx.Response, content_type: str) -> None:
    assert response.status_code == 200, f"{response.status_code}: {response.text[:400]}"
    assert response.headers.get("content-type", "").split(";", 1)[0] == content_type
    assert response.content


def _pdf(response: httpx.Response) -> PdfReader:
    _ok(response, "application/pdf")
    return PdfReader(BytesIO(response.content))


def test_merge_orders_files(client: httpx.Client) -> None:
    files = [
        ("files", ("first.pdf", selected_pages(0), "application/pdf")),
        ("files", ("second.pdf", selected_pages(1), "application/pdf")),
    ]
    reader = _pdf(client.post("/api/merge", files=files, data={"order": "[1,0]"}))
    assert len(reader.pages) == 2
    assert "Keep this line" in reader.pages[0].extract_text()
    assert "Original line" in reader.pages[1].extract_text()


@pytest.mark.parametrize("fields", [
    {"mode": "ranges", "ranges": "1-2,3"},
    {"mode": "chunks", "chunk_size": "2"},
])
def test_split_zip(client: httpx.Client, fields: dict[str, str]) -> None:
    response = _post(client, "split", sample_pdf(), **fields)
    _ok(response, "application/zip")
    with ZipFile(BytesIO(response.content)) as archive:
        names = archive.namelist()
        assert len(names) == 2 and all(name.endswith(".pdf") for name in names)
        first = PdfReader(BytesIO(archive.read(names[0])))
        last = PdfReader(BytesIO(archive.read(names[1])))
    assert len(first.pages) == 2 and len(last.pages) == 1
    assert "Original line" in first.pages[0].extract_text()
    assert "Keep this line" in first.pages[1].extract_text()
    assert not last.pages[0].extract_text().strip()


def test_split_extract_order(client: httpx.Client) -> None:
    reader = _pdf(_post(client, "split", sample_pdf(), mode="extract", pages="[2,1]"))
    assert len(reader.pages) == 2
    assert "Keep this line" in reader.pages[0].extract_text()
    assert "Original line" in reader.pages[1].extract_text()


def test_organize_reorders_and_duplicates(client: httpx.Client) -> None:
    reader = _pdf(_post(client, "organize-pdf", sample_pdf(), order="2,1,2"))
    assert len(reader.pages) == 3
    assert ["Keep this line" in reader.pages[i].extract_text() for i in (0, 2)] == [True, True]
    assert "Original line" in reader.pages[1].extract_text()


def test_compress_preserves_content_and_shrinks(client: httpx.Client) -> None:
    source = compressible_pdf()
    response = _post(client, "compress-pdf", source, mode="lossless")
    reader = _pdf(response)
    assert len(reader.pages) == 1 and "Original line" in reader.pages[0].extract_text()
    assert len(response.content) < len(source)


def test_rotate_only_requested_page(client: httpx.Client) -> None:
    reader = _pdf(_post(client, "rotate-pdf", sample_pdf(), angle="90", pages="2"))
    assert [page.rotation for page in reader.pages] == [0, 90, 0]
    assert "Keep this line" in reader.pages[1].extract_text()


def test_delete_only_requested_page(client: httpx.Client) -> None:
    reader = _pdf(_post(client, "delete-pdf-pages", sample_pdf(), pages="2"))
    assert len(reader.pages) == 2
    assert "Original line" in reader.pages[0].extract_text()
    assert not reader.pages[1].extract_text().strip()


@pytest.mark.parametrize("image_type", [("jpg", "JPEG"), ("png", "PNG")])
@pytest.mark.parametrize("multiple", [False, True])
def test_pdf_to_images(client: httpx.Client, image_type: tuple[str, str], multiple: bool) -> None:
    extension, format_name = image_type
    source = sample_pdf() if multiple else selected_pages(0)
    response = _post(client, f"pdf-to-{extension}", source, dpi="72")
    if multiple:
        _ok(response, "application/zip")
        with ZipFile(BytesIO(response.content)) as archive:
            names = archive.namelist()
            assert len(names) == 3 and all(name.endswith(f".{extension}") for name in names)
            images = [Image.open(BytesIO(archive.read(name))) for name in names]
    else:
        _ok(response, "image/jpeg" if extension == "jpg" else "image/png")
        images = [Image.open(BytesIO(response.content))]
    for image in images:
        assert image.format == format_name and image.size == (420, 540)
        image.load()
    first = images[0].convert("RGB")
    assert ImageChops.difference(first, Image.new("RGB", first.size, "white")).getbbox()


@pytest.mark.parametrize("endpoint,media_type", [
    ("pdf-to-text", "text/plain"),
    ("pdf-to-markdown", "text/markdown"),
    ("pdf-to-html", "text/html"),
])
def test_text_conversions(client: httpx.Client, endpoint: str, media_type: str) -> None:
    response = _post(client, endpoint, sample_pdf())
    _ok(response, media_type)
    assert "Original line" in response.text and "Keep this line" in response.text
    if endpoint == "pdf-to-html":
        assert "<html" in response.text.lower() and "<section" in response.text.lower()
    if endpoint == "pdf-to-markdown":
        assert "---" in response.text


def test_jpg_to_pdf_preserves_order_and_pixels(client: httpx.Client) -> None:
    files = [
        ("files", ("red.jpg", jpeg("red"), "image/jpeg")),
        ("files", ("green.jpg", jpeg("green"), "image/jpeg")),
    ]
    response = client.post("/api/jpg-to-pdf", files=files)
    reader = _pdf(response)
    assert len(reader.pages) == 2
    red, green = (render_page(response.content, index).getpixel((20, 15)) for index in (0, 1))
    assert red[0] > red[1] + 80 and green[1] > green[0] + 50


def test_number_pages_adds_each_number(client: httpx.Client) -> None:
    reader = _pdf(_post(client, "number-pages", sample_pdf(), format="Check {n}/{total}"))
    assert len(reader.pages) == 3
    for index, page in enumerate(reader.pages, 1):
        assert f"Check {index}/3" in page.extract_text()


def test_crop_applies_margins(client: httpx.Client) -> None:
    reader = _pdf(_post(client, "crop-pdf", sample_pdf(), mode="margins",
                        left="10", bottom="10", right="10", top="10"))
    assert len(reader.pages) == 3
    assert all(float(page.mediabox.width) == 400 and float(page.mediabox.height) == 520
               for page in reader.pages)
    assert "Original line" in reader.pages[0].extract_text()


def test_watermark_appears_on_every_page(client: httpx.Client) -> None:
    reader = _pdf(_post(client, "watermark-pdf", sample_pdf(), text="SAMPLE WATERMARK"))
    assert len(reader.pages) == 3
    assert all("SAMPLE WATERMARK" in page.extract_text() for page in reader.pages)


def test_redact_removes_text_covers_it_and_preserves_page_size(client: httpx.Client) -> None:
    source = sample_pdf()
    response = _post(client, "redact-pdf", source, terms="Original line",
                     i_understand_irreversible="true")
    reader = _pdf(response)
    assert int(response.headers["x-matches-redacted"]) >= 1
    assert len(reader.pages) == 3
    assert "Original line" not in reader.pages[0].extract_text()
    assert all(not page.extract_text().strip() for page in reader.pages)
    assert b"Original line" not in response.content
    untouched = ImageChops.difference(render_page(source, 1), render_page(response.content, 1))
    assert ImageStat.Stat(untouched).mean[0] < 3
    source_image, output_image = render_page(source), render_page(response.content)
    boxes = match_boxes(source, "Original line")
    assert boxes, "the fixture must contain a searchable match"
    for x0, y0, x1, y1 in boxes:
        source_area = (x1 - x0) * (y1 - y0)
        assert source_area > 0 and dark_pixels(source_image, (x0, y0, x1, y1)) < 0.8 * source_area
        box = (int(x0 * output_image.width / source_image.width),
               int(y0 * output_image.height / source_image.height),
               int(x1 * output_image.width / source_image.width),
               int(y1 * output_image.height / source_image.height))
        area = (box[2] - box[0]) * (box[3] - box[1])
        assert area > 0 and dark_pixels(output_image, box) > 0.9 * area
    assert (float(reader.pages[0].mediabox.width), float(reader.pages[0].mediabox.height)) == (420, 540)


def test_form_list_and_fill(client: httpx.Client) -> None:
    source = form_pdf()
    assert (PdfReader(BytesIO(source)).get_form_text_fields() or {})["full_name"] == "Visible Value"
    response = _post(client, "pdf-form-filler", source)
    _ok(response, "application/json")
    assert "full_name" in response.json()["fields"]
    filled = _post(client, "pdf-form-filler", source, values=json.dumps({"full_name": "Ada Example"}))
    reader = _pdf(filled)
    assert (reader.get_form_text_fields() or {})["full_name"] == "Ada Example"
    assert field_ink(filled.content) > 20


def test_form_fill_and_flatten_preserves_appearance(client: httpx.Client) -> None:
    source = form_pdf()
    values = json.dumps({"full_name": "Ada Example"})
    filled = _post(client, "pdf-form-filler", source, values=values)
    _pdf(filled)
    flattened = _post(client, "pdf-form-filler", source, values=values, flatten="true")
    reader = _pdf(flattened)
    assert not (reader.get_form_text_fields() or {})
    before = field_ink(filled.content)
    assert before > 20, "the filled fixture must visibly render before flattening"
    assert field_ink(flattened.content) >= before * 0.7


def test_flatten_removes_field_but_keeps_appearance(client: httpx.Client) -> None:
    source = form_pdf()
    before = field_ink(source)
    assert before > 20, "the fixture must visibly render before flattening"
    response = _post(client, "flatten-pdf", source)
    reader = _pdf(response)
    assert not (reader.get_form_text_fields() or {})
    assert field_ink(response.content) >= before * 0.7


def test_sign_adds_typed_signature_on_target_page(client: httpx.Client) -> None:
    reader = _pdf(_post(client, "sign-pdf", sample_pdf(), typed_name="Test Signer",
                        page="2", x="70", y="100"))
    assert len(reader.pages) == 3
    assert "Test Signer" in reader.pages[1].extract_text()
    assert "Test Signer" not in reader.pages[0].extract_text()


def test_protect_adds_password(client: httpx.Client) -> None:
    response = _post(client, "protect-pdf", selected_pages(0), password="test-password")
    reader = _pdf(response)
    assert reader.is_encrypted
    assert reader.decrypt("test-password")
    assert "Original line" in reader.pages[0].extract_text()


def test_unlock_uses_known_password(client: httpx.Client) -> None:
    source = sample_pdf(locked=True)
    assert PdfReader(BytesIO(source)).is_encrypted
    reader = _pdf(_post(client, "unlock-pdf", source, password="test-password"))
    assert not reader.is_encrypted and len(reader.pages) == 3
    assert "Original line" in reader.pages[0].extract_text()


@pytest.mark.parametrize("endpoint", ENDPOINTS)
def test_empty_upload_is_rejected(client: httpx.Client, endpoint: str) -> None:
    field = "files" if endpoint in {"merge", "jpg-to-pdf"} else "file"
    response = client.post(f"/api/{endpoint}", files={field: ("empty.pdf", b"", "application/pdf")})
    assert 400 <= response.status_code < 500, f"{response.status_code}: {response.text[:400]}"
    assert response.json().get("detail")
