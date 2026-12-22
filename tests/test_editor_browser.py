"""Opt-in Chromium round trips. The fixture serves hub responses without starting a server."""
from __future__ import annotations

import io
import os
from pathlib import Path
from typing import Iterator

import pytest
from fastapi.testclient import TestClient

from proofmark_studio.hub_app import app

if os.environ.get("PROOFMARK_EDITOR_BROWSER") != "1":
    pytest.skip("Set PROOFMARK_EDITOR_BROWSER=1 with the editor test extras", allow_module_level=True)

from playwright.sync_api import Page, Route, expect, sync_playwright
from pypdf import PdfReader
from editor_documents import layered_pdf, sample_pdf, scanned_pdf


@pytest.fixture
def editor() -> Iterator[Page]:
    with TestClient(app) as client, sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel=os.environ.get("PROOFMARK_BROWSER_CHANNEL") or None)
        page = browser.new_page()
        page.set_default_timeout(30_000)
        cache = os.environ.get("PROOFMARK_EDITOR_ASSETS")
        requests = []

        def serve(route: Route) -> None:
            request = route.request
            requests.append((request.method, request.url))
            if request.method != "GET":
                route.abort()
                return
            if request.url.startswith("https://cdn.jsdelivr.net/npm/@embedpdf/pdfium@2.15.1/dist/"):
                name = request.url.rsplit("/", 1)[-1]
                if cache and name in {"index.browser.js", "pdfium.wasm"}:
                    route.fulfill(path=Path(cache) / name, headers={"Access-Control-Allow-Origin": "*"})
                    return
                route.continue_()
                return
            if not request.url.startswith("http://localhost/"):
                route.abort()
                return
            response = client.get(request.url, follow_redirects=False)
            route.fulfill(status=response.status_code, headers=dict(response.headers), body=response.content)

        page.context.route("**/*", serve)
        page.goto("http://localhost/edit-pdf")
        yield page
        browser.close()
        assert all(method == "GET" for method, _ in requests)
        assert all(url.startswith(("http://localhost/", "https://cdn.jsdelivr.net/npm/@embedpdf/pdfium@"))
                   for _, url in requests)


def choose(page: Page, data: bytes) -> None:
    page.locator("#file").set_input_files({
        "name": "original.pdf", "mimeType": "application/pdf", "buffer": data,
    })


def downloaded(page: Page) -> PdfReader:
    with page.expect_download() as event:
        page.locator("#download").click()
    assert event.value.suggested_filename == "original-edited.pdf"
    return PdfReader(io.BytesIO(event.value.path().read_bytes()))


@pytest.mark.parametrize("rotated", [False, True])
def test_replace_undo_redo_delete_and_reopen(editor: Page, rotated: bool) -> None:
    choose(editor, sample_pdf(rotated=rotated))
    line = editor.locator("#runs button").filter(has_text="Original line")
    line.click()
    editor.locator("#content").fill("Revised line")
    editor.locator("#apply").click()
    expect(line).to_have_count(0)
    editor.locator("#undo").click()
    expect(line).to_be_visible()
    editor.locator("#redo").click()
    expect(editor.locator("#runs")).to_contain_text("Revised line")
    editor.locator("#next").click()
    editor.locator("#runs button").filter(has_text="Footer").click()
    editor.locator("#delete").click()
    expect(editor.locator("#runs")).not_to_contain_text("Footer")
    pdf = downloaded(editor)
    assert len(pdf.pages) == 3
    first, second, _ = [page.extract_text() for page in pdf.pages]
    assert "Revised line" in first and "Original line" not in first and "Footer" in first
    assert "Keep this line" in second and "Footer" not in second
    assert pdf.pages[0].rotation == (90 if rotated else 0)
    assert b" re" in pdf.pages[0].get_contents().get_data() or b" m" in pdf.pages[0].get_contents().get_data()


def test_add_multiline_text_to_page_without_text(editor: Page) -> None:
    choose(editor, sample_pdf())
    editor.locator("#next").click()
    expect(editor.locator("#runs")).to_contain_text("Keep this line")
    editor.locator("#next").click()
    expect(editor.locator("#empty")).to_be_visible()
    editor.locator("#add").click()
    editor.locator("#content").fill("New text\nCafé")
    editor.locator("#apply").click()
    expect(editor.locator("#runs")).to_contain_text("Café")
    pdf = downloaded(editor)
    text = pdf.pages[2].extract_text()
    assert "New text" in text and "Café" in text


@pytest.mark.parametrize("case", ["empty", "invalid", "oversize", "password"])
def test_bad_input_preserves_the_open_document(editor: Page, case: str) -> None:
    choose(editor, sample_pdf())
    expect(editor.locator("#runs")).to_contain_text("Original line")
    data = {
        "empty": lambda: b"",
        "invalid": lambda: b"%PDF-1.7\nbroken",
        "oversize": lambda: bytes(25 * 1024 * 1024 + 1),
        "password": lambda: sample_pdf(locked=True),
    }[case]()
    choose(editor, data)
    expect(editor.locator("#error")).to_be_visible()
    expect(editor.locator("#runs")).to_contain_text("Original line")


def test_off_page_edit_cannot_replace_the_file(editor: Page) -> None:
    choose(editor, sample_pdf())
    editor.locator("#runs button").filter(has_text="Original line").click()
    editor.locator("#content").fill("Too far across the page")
    editor.locator("#x").fill("415")
    editor.locator("#apply").click()
    expect(editor.locator("#error")).to_be_visible()
    editor.locator("#cancel").click()
    expect(editor.locator("#runs")).to_contain_text("Original line")
    expect(editor.locator("#download")).to_be_disabled()


def test_multiple_selection_preview_cancel_and_reapply(editor: Page) -> None:
    choose(editor, sample_pdf())
    editor.locator("#multiple").check()
    editor.locator("#runs button").filter(has_text="Original line").click()
    editor.locator("#runs button").filter(has_text="Footer").click()
    editor.locator("#combine").click()
    editor.locator("#content").fill("First line\nSecond line")
    editor.locator("#font").select_option("bold")
    editor.locator("#preview").click()
    expect(editor.locator("#status")).to_contain_text("Preview at")
    editor.locator("#cancel").click()
    expect(editor.locator("#runs")).to_contain_text("Original line")
    expect(editor.locator("#download")).to_be_disabled()
    editor.locator("#targets .hit").first.click()
    editor.locator("#content").fill("Discard this preview")
    editor.locator("#preview").click()
    expect(editor.locator("#status")).to_contain_text("Preview at")
    editor.locator("#content").fill("Keep this instead")
    editor.locator("#apply").click()
    expect(editor.locator("#runs")).to_contain_text("Keep this instead")
    text = downloaded(editor).pages[0].extract_text()
    assert "Keep this instead" in text and "Discard this preview" not in text
    assert "Footer" in text and "Original line" not in text


def test_tagged_edit_keeps_structure_and_paint_order(editor: Page) -> None:
    choose(editor, layered_pdf())
    editor.locator("#runs button").filter(has_text="Tagged line").click()
    expect(editor.locator("#runs")).not_to_contain_text("Clipped line")
    expect(editor.locator("#delete")).to_be_enabled()
    expect(editor.locator("#font")).to_be_enabled()
    editor.locator("#content").fill("Changed line")
    editor.locator("#apply").click()
    expect(editor.locator("#runs")).to_contain_text("Changed line")
    first = downloaded(editor).pages[0]
    assert "Changed line" in first.extract_text()
    operations = first.get_contents().operations
    assert any(op == b"BDC" and args[1].get("/MCID") == 3 for args, op in operations)
    text_index = next(i for i, (_, op) in enumerate(operations) if op in (b"Tj", b"TJ"))
    # Text also sets an RGB fill. Find the red overlay, not the first color.
    overlay_index = next(i for i, (args, op) in enumerate(operations)
                         if op == b"rg" and list(args) == [1, 0, 0])
    assert text_index < overlay_index

    editor.locator("#runs button").filter(has_text="Changed line").click()
    editor.locator("#delete").click()
    expect(editor.locator("#empty")).to_be_visible()
    cleared = downloaded(editor).pages[0]
    assert "Changed line" not in cleared.extract_text()
    assert "Clipped line" in cleared.extract_text()
    assert any(op == b"BDC" and args[1].get("/MCID") == 3
               for args, op in cleared.get_contents().operations)


def test_tag_shared_with_artwork_stays_intact(editor: Page) -> None:
    choose(editor, layered_pdf(shared_art=True))
    editor.locator("#runs button").filter(has_text="Tagged line").click()
    expect(editor.locator("#font")).to_be_disabled()
    expect(editor.locator("#delete")).to_be_disabled()
    editor.locator("#content").fill("Updated line")
    editor.locator("#apply").click()
    saved = downloaded(editor).pages[0]
    assert "Updated line" in saved.extract_text()
    assert [a[1]["/MCID"] for a, op in saved.get_contents().operations if op == b"BDC"] == [3]


def test_browser_printed_pdf_groups_letters_and_preserves_tags(editor: Page) -> None:
    source = editor.context.browser.new_page()
    source.set_content(
        '<style>body {font:16pt Arial;margin:36pt}h1 {font-size:27pt}</style>'
        '<h1>Inspection summary</h1><p>Contact office staff for access.</p>'
        '<table><tr><td>Items inspected</td><td>42</td></tr></table>'
    )
    data = source.pdf(format="Letter", tagged=True)
    source.close()
    choose(editor, data)
    runs = editor.locator("#runs button")
    expect(runs).to_have_count(4)
    runs.filter(has_text="Contact office staff").click()
    editor.locator("#content").fill("Please call 987 before entry.")
    editor.locator("#apply").click()
    expect(editor.locator("#runs")).to_contain_text("Please call 987 before entry.")
    runs.filter(has_text="Inspection summary").click()
    editor.locator("#content").fill("Revised quality check 705")
    editor.locator("#apply").click()
    expect(editor.locator("#runs")).to_contain_text("Revised quality check 705")
    saved = downloaded(editor).pages[0]
    text = saved.extract_text()
    assert "Revised quality check 705" in text and "Please call 987 before entry." in text
    assert "Inspection summary" not in text and "Contact office staff" not in text
    assert "Items inspected" in text and "42" in text
    before = PdfReader(io.BytesIO(data)).pages[0]
    assert [args[1]["/MCID"] for args, op in saved.get_contents().operations if op == b"BDC"] == [
        args[1]["/MCID"] for args, op in before.get_contents().operations if op == b"BDC"
    ]


@pytest.mark.parametrize("layout", ["wrap", "fit"])
def test_search_format_keyboard_and_reopen(editor: Page, layout: str) -> None:
    editor.set_viewport_size({"width": 360, "height": 800})
    choose(editor, sample_pdf())
    editor.locator("#search").fill("original")
    visible = editor.locator("#runs button:visible")
    expect(visible).to_have_count(1)
    visible.press("Enter")
    editor.locator("#layout").select_option(layout)
    editor.locator("#width").fill("146")
    editor.locator("#font").select_option("bold")
    editor.locator("#size").fill("19")
    editor.locator("#color").fill("#1138aa")
    editor.locator("#content").fill("Review the project notes today")
    editor.locator("#preview").click()
    expect(editor.locator("#status")).to_contain_text("Preview at")
    editor.locator("#content").press("Control+Enter")
    expect(editor.locator("#download")).to_be_enabled()
    with editor.expect_download() as event:
        editor.keyboard.press("Control+s")
    data = event.value.path().read_bytes()
    assert "Review the project notes today" in " ".join(
        PdfReader(io.BytesIO(data)).pages[0].extract_text().split()
    )
    choose(editor, data)
    expect(editor.locator("#runs button")).to_have_count(4 if layout == "wrap" else 2)
    editor.locator("#runs button").filter(has_text="Review the").click()
    expect(editor.locator("#color")).to_have_value("#1138aa")
    size = float(editor.locator("#size").input_value())
    assert size == 19 if layout == "wrap" else 1 <= size < 19
    assert editor.evaluate("document.documentElement.scrollWidth") <= 360


def test_add_to_scan_then_reopen_and_edit_added_line(editor: Page) -> None:
    data = scanned_pdf()
    choose(editor, data)
    expect(editor.locator("#empty")).to_be_visible()
    editor.locator("#add").click()
    editor.locator("#content").fill("Application received")
    editor.locator("#paper").click(position={"x": 90, "y": 180})
    editor.locator("#apply").click()
    expect(editor.locator("#runs")).to_contain_text("Application received")
    with editor.expect_download() as event:
        editor.locator("#download").click()
    choose(editor, event.value.path().read_bytes())
    editor.locator("#runs button").filter(has_text="Application received").click()
    editor.locator("#content").fill("Application reviewed")
    editor.locator("#apply").click()
    expect(editor.locator("#runs")).to_contain_text("Application reviewed")
    saved = downloaded(editor).pages[0]
    assert "Application reviewed" in saved.extract_text()
    assert "Application received" not in saved.extract_text()
    assert saved.images[0].data == PdfReader(io.BytesIO(data)).pages[0].images[0].data


def test_save_shortcut_in_draft_downloads_the_validated_edit(editor: Page) -> None:
    choose(editor, sample_pdf())
    editor.locator("#runs button").first.click()
    editor.locator("#content").fill("Saved from the keyboard")
    with editor.expect_download(timeout=6000) as event:
        editor.locator("#content").press("Control+s")
    assert event.value.suggested_filename == "original-edited.pdf"
    text = PdfReader(event.value.path()).pages[0].extract_text()
    assert "Saved from the keyboard" in text and "Original line" not in text
    expect(editor.locator("#undo")).to_be_enabled()
