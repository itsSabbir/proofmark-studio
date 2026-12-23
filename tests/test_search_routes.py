"""Canonical URLs must agree across the crawlable directory, schema and sitemap."""
import json
import re
from xml.etree import ElementTree as ET

import pytest
from fastapi.testclient import TestClient

from proofmark_studio import hub_app, tool_registry

client = TestClient(hub_app.app)
ORIGIN = "https://studio.example.org"


def test_site_map_matches_mounted_directory(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PROOFMARK_PUBLIC_ORIGIN", ORIGIN)
    monkeypatch.setattr(tool_registry, "PDF_BASE", "")
    monkeypatch.setattr(tool_registry, "TEXT_BASE", "")
    for entry in tool_registry.TOOLS.values():
        if entry.get("public_path"):
            monkeypatch.setitem(entry, "url", entry["public_path"])
    root = ET.fromstring(client.get("/sitemap.xml").content)
    urls = {loc.text for loc in root.findall(".//{*}loc")}
    home = client.get("/").text
    links = re.findall(r'class="discovery-link" href="([^"]+)"', home)
    assert len(links) == len(set(links)) == 27
    assert {ORIGIN + link for link in links} == urls - {
        ORIGIN + path for path in hub_app.CONTENT_PAGES
    }
    assert {path for path in links if path.startswith("/text")} == {
        "/text", "/text?focus=hidden", "/text?focus=whitespace",
        "/text?focus=typography", "/text?focus=report",
    }
    assert all("127.0.0.1" not in url and "/tool/" not in url for url in urls)


def test_editor_structured_data_and_accessible_examples(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PROOFMARK_PUBLIC_ORIGIN", ORIGIN)
    url = ORIGIN + "/edit-pdf"
    html = client.get("/edit-pdf?sample=1").text
    schema = re.search(r'<script type="application/ld\+json">(.*?)</script>', html)
    assert schema
    graph = {node["@type"]: node for node in json.loads(schema.group(1))["@graph"]}
    assert graph["WebApplication"]["url"] == url
    assert graph["BreadcrumbList"]["itemListElement"][-1]["item"] == url
    assert "How to edit PDF text" in html
    assert '<link rel="canonical" href="' + url + '">' in html


@pytest.mark.parametrize("path", ["/about", "/changelog", "/privacy", "/terms"])
def test_static_page_canonical_path(path: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PROOFMARK_PUBLIC_ORIGIN", ORIGIN)
    html = client.get(path, headers={"host": "untrusted.example"}).text
    assert 'rel="canonical" href="' + ORIGIN + path + '"' in html
    assert '<meta name="description"' in html
    assert "untrusted.example" not in html


def test_search_console_verification_in_initial_head() -> None:
    head = client.get("/").text.split("</head>", 1)[0]
    tags = re.findall(r'<meta name="google-site-verification" content="([\w-]+)"', head)
    assert len(tags) == 1


def test_home_uses_pinned_production_react() -> None:
    page = client.get("/").text
    assert ".development.js" not in page
    assert page.count(".production.min.js") == 2
    assert page.count('integrity="sha384-') >= 3
