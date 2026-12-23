"""Studio and both proxied services use one hosted donation endpoint."""
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from proofmark_studio import hub_app

client = TestClient(hub_app.app)


@pytest.fixture(autouse=True)
def same_origin(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(hub_app, "PROOFMARK_TEXT_BASE", "")


def test_standalone_hub_without_proxy_hides_checkout(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(hub_app, "PROOFMARK_TEXT_BASE", "http://127.0.0.1:8000")
    for path in ("/", "/edit-pdf"):
        assert 'href="/donate"' not in client.get(path).text
    assert client.get("/donate").status_code == 503


def test_checkout_rewrites_precede_sibling_catchalls() -> None:
    config = Path(__file__).resolve().parents[1] / "vercel.json"
    routes = {r["source"]: r["destination"] for r in json.loads(config.read_text())["rewrites"]}
    checkout = "/api/create-checkout-session"
    for prefix, fallback in [("", "/api/:path*"), ("/pdf", "/pdf/:path*"), ("/text", "/text/:path*")]:
        path = prefix + checkout
        assert routes[path] == routes["/text"].rstrip("/") + checkout
        assert list(routes).index(path) < list(routes).index(fallback)


@pytest.mark.parametrize("path", ["/", "/edit-pdf", "/edit-pdf?sample=1"])
def test_donation_keeps_workspace_open(path: str) -> None:
    response = client.get(path)
    assert 'href="/donate" target="_blank" rel="noopener noreferrer"' in response.text


def test_donation_page_requires_deliberate_submit() -> None:
    page = client.get("/donate")
    assert page.status_code == 200
    assert "Support Proofmark" in page.text
    assert 'id="donateAmount"' in page.text and 'id="proceedDonateBtn"' in page.text
    assert "USD" in page.text
    assert "no-store" in page.headers["cache-control"]
    assert "stripe.com" not in page.text
    assert "checkout" not in client.get("/donate/success").text.lower()


def test_pausing_donations_leaves_tools_usable(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TOOL_DONATIONS_ENABLED", "false")
    assert client.get("/donate").status_code == 503
    for path in ("/", "/edit-pdf"):
        page = client.get(path)
        assert page.status_code == 200 and 'href="/donate"' not in page.text
