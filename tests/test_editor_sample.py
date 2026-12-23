"""Both sample entry points must open a document that can be edited and saved."""
import os
import io

import pytest

if os.environ.get("PROOFMARK_EDITOR_BROWSER") != "1":
    pytest.skip("Enable the editor browser tests", allow_module_level=True)

from playwright.sync_api import Page
from pypdf import PdfReader
from test_editor_browser import editor


@pytest.mark.parametrize("deep_link", [False, True])
def test_sample_can_be_edited(editor: Page, deep_link: bool) -> None:
    if deep_link:
        editor.goto(editor.url.split("?")[0] + "?sample=1")
    else:
        editor.locator("#sample").click()
    editor.locator("#runs button").filter(has_text="Project brief").click()
    editor.locator("#content").fill("Team briefing")
    editor.locator("#apply").click()
    with editor.expect_download() as download:
        editor.locator("#download").click()
    data = download.value.path().read_bytes()
    text = PdfReader(io.BytesIO(data)).pages[0].extract_text()
    assert "Team briefing" in text and "Project brief" not in text
    assert "Design review" in text


def test_previous_shell_can_still_open_a_file(editor: Page) -> None:
    from test_editor_browser import choose, sample_pdf
    from proofmark_studio.hub_app import EDITOR_INDEX

    old = EDITOR_INDEX.read_text(encoding="utf-8")
    old = old.replace('<button id="sample">Try a sample PDF</button>', '')
    old = old.replace("?v=__EDITOR_VERSION__", "")
    editor.route("**/legacy-editor", lambda route: route.fulfill(content_type="text/html", body=old))
    editor.goto("http://localhost/legacy-editor")
    assert editor.locator("#sample").count() == 0
    choose(editor, sample_pdf())
    editor.locator("#runs button").filter(has_text="Original line").wait_for(timeout=6000)
