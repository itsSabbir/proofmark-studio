"""Opt-in hosted donation checks with checkout and payment traffic intercepted.

Set PROOFMARK_TEST_ORIGIN and PROOFMARK_EDITOR_BROWSER=1; optionally set
PROOFMARK_BROWSER_CHANNEL to an installed Chromium channel.
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Iterator
from urllib.parse import parse_qs, urljoin, urlsplit

import pytest

from test_studio_browser import ORIGIN, origin_parts, origin_port

from playwright.sync_api import Browser, Page, Request, Route, expect, sync_playwright

from proofmark_studio.tool_registry import TOOLS


CHECKOUT_PATH = "/text/api/create-checkout-session"
FAKE_STRIPE_URL = "https://checkout.stripe.com/c/pay/proofmark-browser-stub"
HUB_ASSETS = {
    "https://unpkg.com/react@18.3.1/umd/react.production.min.js",
    "https://unpkg.com/react-dom@18.3.1/umd/react-dom.production.min.js",
    "https://unpkg.com/@babel/standalone@7.29.0/babel.min.js",
}
PDF_SLUGS = [slug for slug, entry in TOOLS.items()
             if entry["parent"] == "proofmark-pdf" and entry["status"] == "live"]
TEXT_VIEWS = [("text-inspection", ""), ("inspect-hidden", "hidden"),
              ("normalize-whitespace", "whitespace"), ("review-typography", "typography"),
              ("export-cleanup-report", "report")]


@dataclass
class CheckoutCase:
    page: Page
    response: dict = field(default_factory=lambda: {"url": FAKE_STRIPE_URL})
    status: int = 200
    network_failure: bool = False
    delayed: bool = False
    held: list[Route] = field(default_factory=list)
    requests: list[Request] = field(default_factory=list)
    stripe_visits: list[str] = field(default_factory=list)
    blocked: list[str] = field(default_factory=list)


def _same_origin(url: str) -> bool:
    try:
        parts = urlsplit(url)
        return (
            parts.scheme == "https" and parts.hostname == origin_parts.hostname
            and not (parts.hostname == "stripe.com" or parts.hostname.endswith(".stripe.com"))
            and (parts.port or 443) == origin_port
            and parts.username is None and parts.password is None
        )
    except ValueError:
        return False


def _payment_path(path: str) -> bool:
    return any(word in path.lower() for word in ("checkout", "payment", "stripe"))


@pytest.fixture(scope="module")
def browser() -> Iterator[Browser]:
    with sync_playwright() as playwright:
        instance = playwright.chromium.launch(channel=os.environ.get("PROOFMARK_BROWSER_CHANNEL") or None)
        yield instance
        instance.close()


@pytest.fixture
def scenario(browser: Browser, request: pytest.FixtureRequest) -> Iterator[CheckoutCase]:
    enabled = getattr(request, "param", True)
    context = browser.new_context(java_script_enabled=enabled, service_workers="block")
    context.route_web_socket("**/*", lambda socket: socket.close())
    page = context.new_page()
    page.set_default_timeout(45_000)
    case = CheckoutCase(page)

    def guard(route: Route) -> None:
        req = route.request
        target = urlsplit(req.url)
        same_origin = _same_origin(req.url)
        if same_origin and target.path == CHECKOUT_PATH and req.method == "POST" and not target.query:
            case.requests.append(req)
            if case.delayed:
                case.held.append(route)
                return  # Keep the request open until the user cancels it.
            if case.network_failure:
                route.abort()
            else:
                route.fulfill(status=case.status, json=case.response)
        elif req.url == FAKE_STRIPE_URL and req.method == "GET" and req.is_navigation_request():
            case.stripe_visits.append(req.url)
            route.fulfill(status=200, content_type="text/html", body="<title>Stub checkout</title>")
        elif req.method not in {"GET", "HEAD"} or _payment_path(target.path):
            case.blocked.append(f"{req.method} {target.path}")
            route.abort()
        elif not same_origin and req.url not in HUB_ASSETS:
            if req.is_navigation_request():
                case.blocked.append(f"external navigation: {req.url}")
            route.abort()
        elif not req.is_navigation_request():
            # Chrome may cancel speculative asset loads. Let it own the request lifetime.
            route.continue_()
        else:
            response = route.fetch(max_redirects=0)
            location = response.headers.get("location")
            if 300 <= response.status < 400 and location:
                destination = urljoin(req.url, location)
                if not _same_origin(destination) or _payment_path(urlsplit(destination).path):
                    case.blocked.append(f"redirect: {req.url}")
                    route.abort()
                    return
                # Fresh navigations ensure that every redirect hop passes through this guard.
                safe_url = json.dumps(destination).replace("<", "\\u003c")
                route.fulfill(
                    status=200, content_type="text/html",
                    body=f"<script>addEventListener('load', () => setTimeout(() => location.replace({safe_url}), 0))</script>",
                )
            else:
                route.fulfill(response=response)

    context.route("**/*", guard)
    yield case
    # Let intercepted asset responses finish before disposing their request context.
    for tab in context.pages:
        tab.wait_for_load_state("load")
    for pending in case.held:
        pending.abort()
    context.close()
    assert not case.blocked, f"Blocked unsafe browser requests: {case.blocked}"


def _donation_link(page: Page) -> None:
    link = page.locator('a[href="/donate"]:visible').first
    expect(link).to_have_attribute("target", "_blank")
    assert "noopener" in (link.get_attribute("rel") or "").split()


def _open_surface(case: CheckoutCase, surface: str) -> None:
    page = case.page
    path = "/donate" if surface == "page" else "/tool/text-inspection"
    page.goto(f"{ORIGIN}{path}", wait_until="domcontentloaded")
    if surface == "modal":
        page.locator("#donateBtn").click()
        expect(page.locator("#donateModal")).to_be_visible()
    expect(page.locator("input#donateAmount")).to_be_visible()
    expect(page.locator("button#proceedDonateBtn")).to_be_visible()
    expect(page.locator("#donateError")).to_have_count(1)


def _assert_checkout(case: CheckoutCase, amount: str) -> None:
    assert len(case.requests) == 1
    request = case.requests[0]
    assert request.method == "POST" and urlsplit(request.url).path == CHECKOUT_PATH
    assert request.headers.get("content-type", "").split(";", 1)[0].lower() == "application/json"
    body = json.loads(request.post_data or "", parse_int=Decimal, parse_float=Decimal)
    assert isinstance(body, dict) and set(body) == {"amount"}
    assert isinstance(body["amount"], (str, Decimal)) and Decimal(body["amount"]) == Decimal(amount)


@pytest.mark.parametrize("scenario,path,react", [
    (False, "/", False), (True, "/", True),
    *((True, path, False) for path in ["/edit-pdf", "/pdf", *(f"/tool/{slug}" for slug in PDF_SLUGS)]),
], indirect=["scenario"])
def test_donation_link_on_each_surface(scenario: CheckoutCase, path: str, react: bool) -> None:
    assert len(PDF_SLUGS) == 21
    page = scenario.page
    page.goto(f"{ORIGIN}{path}", wait_until="domcontentloaded")
    if path.startswith("/tool/"):
        page.wait_for_url(f"{ORIGIN}/pdf/{path.removeprefix('/tool/')}")
    elif react:
        expect(page.locator(".start-panel")).to_be_visible()
    _donation_link(page)


@pytest.mark.parametrize("slug,focus", TEXT_VIEWS)
def test_text_views_open_modal_before_inspection(scenario: CheckoutCase, slug: str, focus: str) -> None:
    page = scenario.page
    page.goto(f"{ORIGIN}/tool/{slug}", wait_until="domcontentloaded")
    expect(page.locator("#donateBtn")).to_be_visible()
    assert urlsplit(page.url).path.rstrip("/") == "/text"
    assert parse_qs(urlsplit(page.url).query).get("focus", [""])[0] == focus
    page.locator("#donateBtn").click()
    expect(page.locator("#donateModal")).to_be_visible()
    for amount in ("5", "10", "25"):
        page.locator(f"#donateModal .donate-preset-btn[data-amount='{amount}']").click()
        expect(page.locator("#donateAmount")).to_have_value(amount)
    assert not scenario.requests


def test_checkout_preserves_text_draft(scenario: CheckoutCase) -> None:
    page = scenario.page
    page.goto(f"{ORIGIN}/text?focus=hidden")
    page.locator("#inputText").fill("Example draft")
    page.locator("#donateBtn").click()
    with page.context.expect_page(timeout=5000) as opened:
        page.locator("#proceedDonateBtn").click()
    tab = opened.value
    expect(tab).to_have_url(FAKE_STRIPE_URL)
    assert not tab.evaluate("Boolean(window.opener)")
    tab.close()
    expect(page.locator("#inputText")).to_have_value("Example draft")
    expect(page.locator("#donateModal")).to_be_hidden()
    _assert_checkout(scenario, "5")


@pytest.mark.parametrize("surface", ["page", "modal"])
def test_retry_after_lost_response(scenario: CheckoutCase, surface: str) -> None:
    _open_surface(scenario, surface)
    scenario.network_failure = True
    page = scenario.page
    for _ in range(2):
        page.locator("#proceedDonateBtn").click()
        expect(page.locator("#donateError")).to_be_visible()
    keys = [r.headers.get("idempotency-key") for r in scenario.requests]
    assert len(keys) == 2 and keys[0] and keys[0] == keys[1]


def test_close_while_waiting_cancels_navigation(scenario: CheckoutCase) -> None:
    _open_surface(scenario, "modal")
    page = scenario.page
    scenario.delayed = True
    with page.expect_request(f"{ORIGIN}{CHECKOUT_PATH}"):
        page.locator("#proceedDonateBtn").click()
    expect(page.locator("#proceedDonateBtn")).to_be_disabled()
    page.evaluate("window.dispatchEvent(new PageTransitionEvent('pageshow'))")
    expect(page.locator("#proceedDonateBtn")).to_be_disabled()
    with page.expect_event("requestfailed", predicate=lambda req: req.url == ORIGIN + CHECKOUT_PATH):
        page.keyboard.press("Escape")
    expect(page.locator("#donateBtn")).to_be_focused()
    page.locator("#donateBtn").click()
    expect(page.locator("#proceedDonateBtn")).to_be_enabled()
    expect(page.locator("#donateError")).to_be_hidden()
    assert not scenario.stripe_visits


def test_pdf_link_opens_amount_page_in_separate_tab(scenario: CheckoutCase) -> None:
    page = scenario.page
    page.goto(f"{ORIGIN}/pdf/merge-pdf", wait_until="domcontentloaded")
    with page.context.expect_page() as opened:
        page.locator('a[href="/donate"]').click()
    tab = opened.value
    expect(tab).to_have_url(f"{ORIGIN}/donate")
    expect(tab.locator("#proceedDonateBtn")).to_be_enabled()
    for amount in ("10", "25", "5"):
        tab.locator(f'button[data-amount="{amount}"]').click()
        expect(tab.locator("#donateAmount")).to_have_value(amount)
    assert not tab.evaluate("Boolean(window.opener)")
    assert page.url == f"{ORIGIN}/pdf/merge-pdf" and not scenario.requests


@pytest.mark.parametrize("surface", ["page", "modal"])
@pytest.mark.parametrize("mode_amount", [
    ("success", "5"), ("success", "5.15"),
    ("invalid", "0"), ("invalid", "500.01"), ("invalid", "5.151"),
    ("server", "5"), ("network", "5"), ("http", "5"), ("lookalike", "5"),
])
def test_checkout(scenario: CheckoutCase, surface: str, mode_amount: tuple[str, str]) -> None:
    mode, amount = mode_amount
    if mode == "server":
        scenario.status, scenario.response = 503, {"error": "Checkout unavailable"}
    elif mode == "http":
        scenario.response = {"url": "http://checkout.stripe.com/c/pay/proofmark-browser-stub"}
    elif mode == "lookalike":
        scenario.response = {"url": "https://checkout.stripe.com.evil.test/c/pay/proofmark-browser-stub"}
    scenario.network_failure = mode == "network"
    _open_surface(scenario, surface)
    page = scenario.page
    original_url = page.url
    expect(page.locator("#donateAmount")).to_have_value("5")
    if amount != "5":
        page.locator("#donateAmount").fill(amount)
    page.locator("#proceedDonateBtn").click()
    if mode == "success":
        page.wait_for_url(FAKE_STRIPE_URL)
        _assert_checkout(scenario, amount)
        assert scenario.stripe_visits == [FAKE_STRIPE_URL]
        return
    expect(page.locator("#donateError")).to_be_visible()
    expect(page.locator("#donateError")).not_to_be_empty()
    expect(page.locator("#proceedDonateBtn")).to_be_enabled()
    assert page.url == original_url and not scenario.stripe_visits
    if mode == "invalid":
        assert not scenario.requests
    else:
        _assert_checkout(scenario, "5")
