# Direct disabled visits return 404; the catalog route keeps its paused stub.
"""Hub catalog, editor entry, and worker policy integration tests."""
import re
from pathlib import Path
from typing import Optional

import pytest
from fastapi.testclient import TestClient

from proofmark_studio import hub_app
from web_app import app

client = TestClient(app)

WORKER_CSP = (
    "default-src 'none'; "
    "script-src 'self' 'wasm-unsafe-eval' blob:; "
    "connect-src 'self' https://cdn.jsdelivr.net/npm/@embedpdf/pdfium@2.15.1/dist/; "
    "object-src 'none'; base-uri 'none';"
)


@pytest.mark.parametrize("flag", [None, "true"])
def test_edit_pdf_catalog_redirect_and_editor(
    monkeypatch: pytest.MonkeyPatch, flag: Optional[str]
) -> None:
    if flag is None:
        monkeypatch.delenv("TOOL_EDIT_PDF_ENABLED", raising=False)
    else:
        monkeypatch.setenv("TOOL_EDIT_PDF_ENABLED", flag)
    monkeypatch.delenv("PROOFMARK_SHOW_ALL_TILES", raising=False)

    entry = client.get("/api/tools").json()["tools"]["edit-pdf"]
    assert entry["status"] == "live"
    assert entry["parent"] is None
    assert entry["url"] == "/edit-pdf"
    assert entry["display"] is True
    assert "/edit-pdf</loc>" in client.get("/sitemap.xml").text

    redirect = client.get("/tool/edit-pdf", follow_redirects=False)
    assert redirect.status_code == 307
    assert redirect.headers["location"] == "/edit-pdf"

    response = client.get(redirect.headers["location"])
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/html")
    assert response.headers["cache-control"] == "no-store"
    assert re.search(
        r"<title\b[^>]*>[^<]*Edit PDF[^<]*</title>", response.text, re.I
    )
    assert "/static/editor/app.js" in response.text
    for field in ("content", "search"):
        assert re.search(fr'<(?:textarea|input) id="{field}"[^>]*spellcheck="false"', response.text)
    assert client.get("/static/editor.html").status_code == 404


@pytest.mark.parametrize("show_all", ["false", "true"])
@pytest.mark.parametrize("flag", ["false", " 0 ", "OFF"])
def test_disabled_editor_is_hidden_and_direct_route_is_blocked(
    monkeypatch: pytest.MonkeyPatch, show_all: str, flag: str
) -> None:
    monkeypatch.setenv("TOOL_EDIT_PDF_ENABLED", flag)
    monkeypatch.setenv("PROOFMARK_SHOW_ALL_TILES", show_all)

    entry = client.get("/api/tools").json()["tools"]["edit-pdf"]
    assert entry["status"] == "planned"
    assert entry["paused"] is True
    assert entry["url"] is None
    assert entry["display"] is False
    assert "/edit-pdf</loc>" not in client.get("/sitemap.xml").text

    paused = client.get("/tool/edit-pdf", follow_redirects=False)
    assert paused.status_code == 200
    assert "Return to the hub" in paused.text
    assert "/static/editor/app.js" not in paused.text
    direct = client.get("/edit-pdf")
    assert direct.status_code == 404
    assert direct.headers["cache-control"] == "no-store"


def test_missing_editor_shell_returns_server_error(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.delenv("TOOL_EDIT_PDF_ENABLED", raising=False)
    monkeypatch.setattr(hub_app, "EDITOR_INDEX", tmp_path / "missing.html")
    assert client.get("/edit-pdf").status_code == 500


def test_worker_csp_is_scoped_to_worker_script(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("TOOL_EDIT_PDF_ENABLED", raising=False)
    worker = client.get("/static/editor/worker.js")
    assert worker.status_code == 200
    assert worker.headers["content-security-policy"] == WORKER_CSP
    assert worker.headers["x-content-type-options"] == "nosniff"

    for path in (
        "/", "/edit-pdf", "/static/editor/app.js", "/static/editor/worker.js.map"
    ):
        response = client.get(path)
        policy = response.headers["content-security-policy"]
        assert policy == hub_app.SECURITY_HEADERS["Content-Security-Policy"]
        assert "'wasm-unsafe-eval'" not in policy
        assert "https://cdn.jsdelivr.net" not in policy


def test_editor_and_hub_reference_a_served_icon(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("TOOL_EDIT_PDF_ENABLED", raising=False)
    for path in ("/", "/edit-pdf"):
        icon = re.search(r'<link rel="icon" href="([^"]+)"', client.get(path).text)
        assert icon
        response = client.get(icon.group(1))
        assert response.status_code == 200
        assert response.headers["content-type"].startswith("image/svg+xml")
