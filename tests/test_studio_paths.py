"""Public routes that must work without relying on the catalog app loading."""
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from proofmark_studio.hub_app import app

client = TestClient(app)


def test_directory_is_rendered_on_first_response(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TOOL_MERGE_PDF_ENABLED", "false")
    response = client.get("/")
    assert 'href="/tool/edit-pdf"' in response.text
    assert 'href="/tool/merge-pdf"' not in response.text
    assert 'href="/tool/word-to-pdf"' not in response.text
    assert 'rel="canonical"' in response.text
    assert response.headers["cache-control"] == "no-store"


def test_search_destinations_are_public_and_flagged(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PROOFMARK_PUBLIC_ORIGIN", "https://studio.example.org")
    for path in ["/robots.txt", "/sitemap.xml", "/edit-pdf", "/"]:
        page = client.get(path, headers={"host": "irrelevant.example.org"})
        assert "https://studio.example.org/" in page.text
        assert "irrelevant.example.org" not in page.text
    sitemap = client.get("/sitemap.xml").text
    assert "/local-projects" not in sitemap and "/edit-pdf</loc>" in sitemap
    monkeypatch.setenv("TOOL_EDIT_PDF_ENABLED", "false")
    assert "edit-pdf" not in client.get("/sitemap.xml").text


@pytest.mark.parametrize("slug", ["merge-pdf", "split-pdf"])
def test_pdf_navigation_returns_to_correct_tool(slug: str) -> None:
    response = client.get("/" + slug, follow_redirects=False)
    assert response.status_code in (307, 308)
    assert response.headers["location"] == "/tool/" + slug


def test_analysis_rewrite_precedes_pdf_fallback() -> None:
    config = Path(__file__).resolve().parents[1] / "vercel.json"
    routes = {r["source"]: r["destination"] for r in json.loads(config.read_text())["rewrites"]}
    assert list(routes).index("/api/analyze") < list(routes).index("/api/:path*")
    assert routes["/api/analyze"] == routes["/text"].rstrip("/") + "/api/analyze"


def test_donation_return_never_asserts_a_payment() -> None:
    page = client.get("/donate/success")
    assert page.status_code == 200
    assert "Stripe" in page.text and "payment was processed" not in page.text
    assert client.get("/donate/cancel", follow_redirects=False).headers["location"] == "/"


def test_editor_demo_is_flagged(monkeypatch: pytest.MonkeyPatch) -> None:
    page = client.get("/edit-pdf")
    assert 'id="sample"' in page.text
    from proofmark_studio import __version__
    assert f'/static/editor/app.js?v={__version__}' in page.text
    assert "sample" in client.get("/").text
    monkeypatch.setenv("TOOL_EDIT_PDF_ENABLED", "false")
    assert client.get("/edit-pdf").status_code == 404
