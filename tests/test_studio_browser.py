"""Opt-in hosted browser workflows using synthetic documents and text.

Set PROOFMARK_TEST_ORIGIN and PROOFMARK_EDITOR_BROWSER=1. The browser channel
matches PROOFMARK_BROWSER_CHANNEL from the editor suite.
"""
from __future__ import annotations

import json
import os
from io import BytesIO
from typing import Iterator
from urllib.parse import parse_qs, urlsplit

import pytest

ORIGIN = os.environ.get("PROOFMARK_TEST_ORIGIN", "").strip()
if not ORIGIN or os.environ.get("PROOFMARK_EDITOR_BROWSER") != "1":
    pytest.skip("Set PROOFMARK_TEST_ORIGIN and PROOFMARK_EDITOR_BROWSER=1", allow_module_level=True)

try:
    origin_parts = urlsplit(ORIGIN)
    origin_port = origin_parts.port or 443
    valid_origin = (
        origin_parts.scheme == "https" and bool(origin_parts.hostname)
        and origin_parts.username is None and origin_parts.password is None
        and origin_parts.path in ("", "/") and not origin_parts.query and not origin_parts.fragment
    )
except ValueError as exc:
    raise pytest.UsageError("PROOFMARK_TEST_ORIGIN must be an HTTPS origin") from exc
if not valid_origin:
    raise pytest.UsageError("PROOFMARK_TEST_ORIGIN must be an HTTPS origin without a path")
ORIGIN = ORIGIN.rstrip("/")

from playwright.sync_api import Browser, Download, Page, Route, expect, sync_playwright
from pypdf import PdfReader

from editor_documents import sample_pdf
from hosted_samples import form_pdf


_ALLOWED_POSTS = {"/api/analyze", "/api/pdf-form-filler", "/api/redact-pdf"}


@pytest.fixture(scope="module")
def browser() -> Iterator[Browser]:
    with sync_playwright() as playwright:
        instance = playwright.chromium.launch(channel=os.environ.get("PROOFMARK_BROWSER_CHANNEL") or None)
        yield instance
        instance.close()


@pytest.fixture
def page(browser: Browser) -> Iterator[Page]:
    context = browser.new_context(accept_downloads=True)
    blocked_writes: list[str] = []

    def guard(route: Route) -> None:
        request = route.request
        destination = urlsplit(request.url)
        same_origin = (
            destination.scheme == "https" and destination.hostname == origin_parts.hostname
            and (destination.port or 443) == origin_port
        )
        path = destination.path.lower()
        if "checkout" in path or "payment" in path:
            blocked_writes.append(path)
            route.abort()
        elif not same_origin:
            route.abort()
        elif request.method not in {"GET", "HEAD"} and not (
            request.method == "POST" and path in _ALLOWED_POSTS
        ):
            blocked_writes.append(path)
            route.abort()
        else:
            route.continue_()

    context.route("**/*", guard)
    tab = context.new_page()
    tab.set_default_timeout(45_000)
    tab.set_default_navigation_timeout(60_000)
    yield tab
    context.close()
    assert not blocked_writes, f"Unexpected blocked payment or write request: {blocked_writes}"


def _inspect(page: Page) -> None:
    page.locator("#inputText").fill("alpha\u200bbeta")
    with page.expect_response(lambda response: (
        urlsplit(response.url).path == "/api/analyze" and response.request.method == "POST"
    )) as event:
        page.locator("#cleanBtn").click()
    assert event.value.status == 200
    expect(page.locator("#outputText")).to_have_text("alphabeta")


@pytest.mark.parametrize("case", [
    ("text-inspection", "", "Inspect and Clean Text", "Text Inspection and Cleanup | ProofMark Studio"),
    ("inspect-hidden", "hidden", "Find Hidden Unicode Characters", "Find Hidden Unicode Characters | ProofMark Studio"),
    ("normalize-whitespace", "whitespace", "Normalize Unicode Whitespace", "Normalize Unicode Whitespace | ProofMark Studio"),
    ("review-typography", "typography", "Review Typography and Smart Quotes", "Review Typography and Smart Quotes | ProofMark Studio"),
    ("export-cleanup-report", "report", "Export a Text Cleanup Report", "Export a Text Cleanup Report | ProofMark Studio"),
])
def test_text_tool_entry(page: Page, case: tuple[str, str, str, str]) -> None:
    slug, focus, heading, title = case
    page.goto(f"{ORIGIN}/tool/{slug}", wait_until="domcontentloaded")
    destination = urlsplit(page.url)
    assert destination.path.rstrip("/") == "/text"
    assert parse_qs(destination.query).get("focus", [""])[0] == focus
    expect(page.get_by_role("heading", name=heading, level=1)).to_be_visible()
    expect(page).to_have_title(title)
    expect(page.locator("#inputText")).to_be_visible()


def test_related_tool_preserves_inspected_draft(page: Page) -> None:
    page.goto(f"{ORIGIN}/text?focus=hidden", wait_until="domcontentloaded")
    _inspect(page)
    with page.context.expect_page() as event:
        page.get_by_role("link", name="Cleanup Report (opens in a new tab)").click()
    related = event.value
    expect(related).to_have_url(f"{ORIGIN}/text?focus=report")
    expect(related.locator("#inputText")).to_have_value("")
    related.close()
    expect(page.locator("#inputText")).to_have_value("alpha\u200bbeta")
    expect(page.locator("#outputText")).to_have_text("alphabeta")


def test_cleanup_and_json_export(page: Page) -> None:
    page.goto(f"{ORIGIN}/tool/export-cleanup-report", wait_until="domcontentloaded")
    _inspect(page)
    expect(page.locator("#inputText")).to_have_value("alpha\u200bbeta")
    with page.expect_download() as event:
        page.locator("#exportBtn").click()
    download = event.value
    assert download.suggested_filename.endswith(".json")
    report = json.loads(download.path().read_text(encoding="utf-8"))
    assert report["mode"] == "balanced"
    assert report["cleaned_text"] == "alphabeta" and report["total_issues"] == 1
    assert any(issue["codepoint"] == "U+200B" for issue in report["issues"])


def test_zero_donation_rejected_without_checkout(page: Page) -> None:
    page.goto(f"{ORIGIN}/tool/text-inspection", wait_until="domcontentloaded")
    _inspect(page)
    page.locator("#donateBtn").click()
    expect(page.locator("#donateModal")).to_be_visible()
    page.locator("#donateAmount").fill("0")
    page.locator("#proceedDonateBtn").click()
    expect(page.locator("#donateError")).to_contain_text("$1")
    expect(page.locator("#donateModal")).to_be_visible()


def test_form_filler_discovers_fields_and_downloads(page: Page) -> None:
    page.goto(f"{ORIGIN}/tool/pdf-form-filler", wait_until="domcontentloaded")
    page.locator("#pdfformfillerFileInput").set_input_files({
        "name": "sample-form.pdf", "mimeType": "application/pdf", "buffer": form_pdf(),
    })
    submit = page.locator("#pdfformfillerSubmitBtn")
    expect(submit).to_be_enabled()
    submit.click()
    expect(page.locator("#discoveredFields")).to_contain_text("full_name")
    field = page.locator("#discoveredFields input")
    expect(field).to_have_count(1)
    field.fill("Ada Example")
    with page.expect_download() as event:
        submit.click()
    download = event.value
    assert download.suggested_filename.endswith(".pdf")
    reader = PdfReader(BytesIO(download.path().read_bytes()))
    assert (reader.get_form_text_fields() or {})["full_name"] == "Ada Example"


def test_redaction_without_match_does_not_download(page: Page) -> None:
    page.add_init_script("""(() => {
        window.blockedDownloads = [];
        const click = HTMLAnchorElement.prototype.click;
        HTMLAnchorElement.prototype.click = function () {
            if (this.hasAttribute('download')) { window.blockedDownloads.push(this.download); return; }
            return click.call(this);
        };
    })();""")
    downloads: list[str] = []

    def cancel_download(download: Download) -> None:
        downloads.append(download.suggested_filename)
        download.cancel()

    page.on("download", cancel_download)
    page.goto(f"{ORIGIN}/tool/redact-pdf", wait_until="domcontentloaded")
    page.locator("#redactpdfFileInput").set_input_files({
        "name": "sample.pdf", "mimeType": "application/pdf", "buffer": sample_pdf(),
    })
    page.locator("textarea[name='terms']").fill("No such synthetic phrase")
    page.locator("input[name='i_understand_irreversible']").check()
    with page.expect_response(lambda response: (
        urlsplit(response.url).path == "/api/redact-pdf" and response.request.method == "POST"
    )) as event:
        page.locator("#redactpdfSubmitBtn").click()
    assert event.value.status == 200 and event.value.headers.get("x-matches-redacted") == "0"
    expect(page.locator("#redactpdfStatus")).to_contain_text("No matching text")
    assert page.evaluate("window.blockedDownloads") == []
    assert downloads == []
