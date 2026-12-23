"""Opt-in crawl of the public suite. Google index status requires Search Console."""
from __future__ import annotations

import json
from html.parser import HTMLParser
from urllib.parse import urljoin
from xml.etree import ElementTree

import httpx
import pytest

from test_hosted_tools import ORIGIN
from proofmark_studio.tool_registry import TOOLS

BASE = ORIGIN.rstrip("/")
TOOLS_BY_PATH = {
    str(entry["public_path"]): slug for slug, entry in TOOLS.items()
    if entry["status"] == "live"
}


class Page(HTMLParser):
    def __init__(self, response: httpx.Response) -> None:
        super().__init__()
        self.meta: dict[str, str] = {}
        self.canonical: list[str] = []
        self.links: set[str] = set()
        self.schema: list[dict] = []
        self.titles: list[str] = []
        self.headings: list[str] = []
        self.field = ""
        self.buffer = ""
        self.feed(response.text)
        self.close()

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        values = {key: value or "" for key, value in attrs}
        if tag == "link" and values.get("rel") == "canonical":
            self.canonical.append(values["href"])
        if tag == "a" and "href" in values:
            self.links.add(urljoin(BASE + "/", values["href"]))
        if tag == "meta":
            name = values.get("name") or values.get("property")
            if name:
                self.meta[name] = values.get("content", "")
        if tag in ("title", "h1") or (tag == "script" and values.get("type") == "application/ld+json"):
            self.field, self.buffer = tag, ""

    def handle_data(self, data: str) -> None:
        if self.field:
            self.buffer += data

    def handle_endtag(self, tag: str) -> None:
        if tag != self.field:
            return
        if tag == "title":
            self.titles.append(self.buffer.strip())
        elif tag == "h1":
            self.headings.append(self.buffer.strip())
        elif tag == "script":
            value = json.loads(self.buffer)
            self.schema.extend(value.get("@graph", [value]))
        self.field = ""


@pytest.fixture(scope="module")
def pages() -> dict[str, Page]:
    with httpx.Client(base_url=BASE, timeout=30, follow_redirects=False) as client:
        robots = client.get("/robots.txt")
        assert robots.status_code == 200
        assert f"Sitemap: {BASE}/sitemap.xml" in robots.text
        sitemap = client.get("/sitemap.xml")
        assert sitemap.status_code == 200
        root = ElementTree.fromstring(sitemap.content)
        urls = [item.text for item in root.findall(".//{*}loc")]
        assert len(urls) == len(set(urls))
        expected_paths = set(TOOLS_BY_PATH) | {"/", "/about", "/privacy", "/terms", "/changelog"}
        assert set(urls) == {BASE + path for path in expected_paths}
        # Fetch only the expected same-origin paths. Do not follow sitemap input.
        result = {}
        for path in sorted(expected_paths):
            response = client.get(path)
            assert response.status_code == 200, path
            assert "noindex" not in response.headers.get("x-robots-tag", "").lower(), path
            page = Page(response)
            assert page.canonical == [BASE + path], path
            assert "noindex" not in page.meta.get("robots", "").lower(), path
            assert page.meta.get("description"), path
            result[path] = page
        return result


def test_directory_and_metadata(pages: dict[str, Page]) -> None:
    assert len(TOOLS_BY_PATH) == 27
    assert {BASE + path for path in TOOLS_BY_PATH} <= pages["/"].links
    assert len({pages[path].titles[0] for path in TOOLS_BY_PATH}) == len(TOOLS_BY_PATH)
    assert len({pages[path].meta["description"] for path in TOOLS_BY_PATH}) == len(TOOLS_BY_PATH)


@pytest.mark.parametrize("path", TOOLS_BY_PATH)
def test_tool_discovery(pages: dict[str, Page], path: str) -> None:
    page = pages[path]
    assert len(page.titles) == 1 and page.titles[0]
    assert len(page.headings) == 1 and page.headings[0]
    assert page.meta["og:url"] == BASE + path
    assert page.meta["og:image"] == BASE + "/og/" + TOOLS_BY_PATH[path] + ".png"
    assert any(
        item.get("@type") in {"WebApplication", "SoftwareApplication"} and item.get("url") == BASE + path
        for item in page.schema
    )
    assert any(item.get("@type") == "BreadcrumbList" for item in page.schema)
