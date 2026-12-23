"""Direct checks for search metadata and the no-script directory."""
from __future__ import annotations

from html import escape
import json
import re

import pytest

from proofmark_studio import discovery, feature_flags, tool_registry


TEMPLATE = (
    '<html><head><!--studio-head--></head><body>'
    '<div id="root"><!--studio-directory--></div></body></html>'
)


def _clear_tool_flags(monkeypatch: pytest.MonkeyPatch) -> None:
    for slug in tool_registry.TOOLS:
        monkeypatch.delenv(feature_flags.flag_env_name(slug), raising=False)


def test_home_contains_metadata_and_truthful_structured_data(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("PROOFMARK_PUBLIC_ORIGIN", raising=False)
    page = discovery.render_home(TEMPLATE)
    origin = discovery.DEFAULT_PUBLIC_ORIGIN

    assert "<!--studio-head-->" not in page
    assert "<!--studio-directory-->" not in page
    assert "<title>Free Online PDF and Text Tools | ProofMark Studio</title>" in page
    assert f'<link rel="canonical" href="{origin}/">' in page
    assert '<meta name="description"' in page
    assert f'<meta property="og:url" content="{origin}/">' in page
    assert '<meta property="og:title"' in page
    assert '<meta property="og:description"' in page
    assert f'<meta property="og:image" content="{origin}/og/proofmark-studio.png">' in page
    assert '<meta name="twitter:card" content="summary_large_image">' in page
    assert '<meta name="twitter:title"' in page
    assert '<meta name="twitter:description"' in page
    assert '<meta name="twitter:image"' in page

    match = re.search(r'<script type="application/ld\+json">(.*?)</script>', page)
    assert match is not None
    structured = json.loads(match.group(1))
    assert structured["@context"] == "https://schema.org"
    items = {entry["@type"]: entry for entry in structured["@graph"]}
    assert set(items) == {"WebSite", "WebApplication"}
    for entry in items.values():
        assert entry["name"] == "ProofMark Studio"
        assert entry["url"] == f"{origin}/"
        assert "aggregateRating" not in entry
        assert "review" not in entry


def test_directory_lists_only_enabled_live_tools_with_destinations(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _clear_tool_flags(monkeypatch)
    monkeypatch.setenv("PROOFMARK_SHOW_ALL_TILES", "true")
    page = discovery.render_home(TEMPLATE)

    assert '<div id="root"><section class="discovery"' in page
    assert '<h1>PDF and text tools</h1>' in page
    assert "Some tools require JavaScript" in page
    for slug, entry in tool_registry.TOOLS.items():
        href = f'href="/tool/{slug}"'
        if str(entry["url"]).startswith("/"):
            href = f'href="{entry["url"]}"'
        if entry["status"] == "live" and entry["url"]:
            assert href in page, slug
            assert escape(str(entry["title"])) in page
            assert escape(str(entry["desc"])) in page
            group = tool_registry.GROUPS[str(entry["group"])]
            assert escape(group["label"]) in page
        else:
            assert href not in page, slug


def test_directory_reflects_flag_changes_on_each_render(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _clear_tool_flags(monkeypatch)
    monkeypatch.setenv("TOOL_MERGE_PDF_ENABLED", "false")
    monkeypatch.setenv("TOOL_EDIT_PDF_ENABLED", "off")
    disabled = discovery.render_home(TEMPLATE)
    assert 'href="/tool/merge-pdf"' not in disabled
    assert 'href="/edit-pdf"' not in disabled
    assert 'href="/tool/split-pdf"' in disabled

    monkeypatch.delenv("TOOL_MERGE_PDF_ENABLED")
    assert 'href="/tool/merge-pdf"' in discovery.render_home(TEMPLATE)


def test_directory_has_an_empty_state_when_every_tool_is_disabled(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for slug in tool_registry.TOOLS:
        monkeypatch.setenv(feature_flags.flag_env_name(slug), "false")
    page = discovery.render_home(TEMPLATE)

    assert "No tools are currently available." in page
    assert 'href="/tool/' not in page


def test_directory_escapes_catalog_text(monkeypatch: pytest.MonkeyPatch) -> None:
    title = '<img src=x onerror="alert(1)">'
    description = '<script>alert("x")</script> & more'
    label = 'Group <script>alert("y")</script>'
    monkeypatch.setitem(
        tool_registry.TOOLS,
        "example-tool",
        {
            "title": title,
            "desc": description,
            "group": "example-group",
            "status": "live",
            "parent": None,
            "url": "/example",
        },
    )
    monkeypatch.setitem(tool_registry.GROUPS, "example-group", {"label": label})
    monkeypatch.delenv("TOOL_EXAMPLE_TOOL_ENABLED", raising=False)
    page = discovery.render_home(TEMPLATE)

    assert escape(title) in page
    assert escape(description) in page
    assert escape(label) in page
    assert title not in page
    assert description not in page
    assert label not in page


def test_editor_metadata_uses_direct_editor_canonical(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("PROOFMARK_PUBLIC_ORIGIN", "https://search.example:8443/")
    head = discovery.editor_head()

    assert "<title>Edit PDF Text Online for Free | ProofMark Studio</title>" in head
    assert '<link rel="canonical" href="https://search.example:8443/edit-pdf">' in head
    assert '<meta property="og:url" content="https://search.example:8443/edit-pdf">' in head
    assert '<meta property="og:image" content="https://search.example:8443/og/edit-pdf.png">' in head
    assert '<meta name="twitter:title"' in head
    assert '<meta name="twitter:description"' in head
    assert "Change, add, or remove PDF text" in head


def test_configured_origin_is_used_for_home_structured_data(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("PROOFMARK_PUBLIC_ORIGIN", "https://search.example:8443/")
    page = discovery.render_home(TEMPLATE)
    assert '<link rel="canonical" href="https://search.example:8443/">' in page
    assert '"url": "https://search.example:8443/"' in page


@pytest.mark.parametrize(
    "value",
    [
        "http://search.example",
        "https://search.example/path",
        "https://user:pass@search.example",
        "https://search.example?query=1",
        "https://search.example#fragment",
        'https://search.example\"/><script>alert(1)</script>',
        "https://search.example\n.attacker.example",
        "https://search.example:99999",
    ],
)
def test_invalid_configured_origin_falls_back_to_public_default(
    monkeypatch: pytest.MonkeyPatch, value: str,
) -> None:
    monkeypatch.setenv("PROOFMARK_PUBLIC_ORIGIN", value)
    assert discovery.public_origin() == discovery.DEFAULT_PUBLIC_ORIGIN
    head = discovery.editor_head()
    assert f'href="{discovery.DEFAULT_PUBLIC_ORIGIN}/edit-pdf"' in head
    assert "<script>alert(1)</script>" not in head